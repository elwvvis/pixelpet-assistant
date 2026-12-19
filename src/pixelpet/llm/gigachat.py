from __future__ import annotations

import base64
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, TypeVar
from uuid import uuid4

import httpx

from pixelpet.errors import GigaConnectionError, PetError
from pixelpet.llm.giga_tls import tls_context
from pixelpet.llm.wire import bounded_chunks, response_lines
from pixelpet.models import Analysis, Answer

if TYPE_CHECKING:
    from pixelpet.config import Settings

BASE_URL = "https://api.giga.chat/v1"
MODEL = "GigaChat-2-Pro"
_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
_INVALID = "GigaChat вернул некорректный ответ. Попробуйте ещё раз."
_KEY_ERROR = "Проверьте ключ авторизации GigaChat API для физических лиц."
_CONNECT_TIMEOUTS = (4.0, 6.0, 10.0)
_Result = TypeVar("_Result", Analysis, Answer)


@contextmanager
def _client() -> Iterator[httpx.Client]:
    try:
        with httpx.Client(
            verify=tls_context(),
            trust_env=False,
            follow_redirects=False,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        ) as client:
            yield client
    except httpx.TimeoutException:
        raise GigaConnectionError("GigaChat не ответил вовремя.") from None
    except (httpx.HTTPError, OSError):
        raise GigaConnectionError("Нет связи с GigaChat. Проверьте сеть и сертификаты.") from None
    except (ValueError, KeyError, TypeError, IndexError, RecursionError):
        raise PetError(_INVALID) from None


@contextmanager
def _post(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    data: dict[str, str] | None = None,
    json_body: dict[str, object] | None = None,
) -> Iterator[httpx.Response]:
    with ExitStack() as stack:
        for seconds in _CONNECT_TIMEOUTS:
            try:
                response = stack.enter_context(
                    client.stream(
                        "POST",
                        url,
                        headers=headers,
                        data=data,
                        json=json_body,
                        timeout=httpx.Timeout(timeout, connect=seconds),
                    )
                )
            except httpx.ConnectTimeout:
                continue
            yield response
            return
    phase = "авторизации" if url == _OAUTH_URL else "модели"
    raise GigaConnectionError(f"Не удалось подключиться к серверу {phase} GigaChat.")


def _check(response: httpx.Response) -> None:
    if response.status_code == 401:
        raise PetError(_KEY_ERROR)
    if response.status_code == 403:
        raise PetError("GigaChat отказал в доступе. Проверьте права проекта и доступ к модели.")
    if response.status_code == 402:
        raise PetError("Закончились токены модели. Проверьте лимиты в кабинете GigaChat.")
    if response.status_code == 413:
        raise PetError("Документ слишком большой для GigaChat. Разделите его на части.")
    if response.status_code == 422:
        raise PetError(
            "GigaChat отклонил запрос. Возможно, текст не помещается в контекст модели. "
            "Разделите документ на части."
        )
    if response.status_code == 400:
        raise PetError("GigaChat отклонил параметры запроса. Проверьте модель и объём текста.")
    if response.status_code == 429:
        raise PetError("Слишком много запросов к GigaChat. Попробуйте позже.")
    if response.is_server_error:
        raise GigaConnectionError(f"Сервис GigaChat недоступен (HTTP {response.status_code}).")
    if not response.is_success:
        raise PetError(f"Ошибка GigaChat (HTTP {response.status_code}).")


def _read(response: httpx.Response) -> dict[str, object]:
    _check(response)
    data = json.loads(b"".join(bounded_chunks(response)))
    if not isinstance(data, dict):
        raise PetError(_INVALID)
    return data


def _token(client: httpx.Client, key: str) -> str:
    try:
        identifier, _, secret = base64.b64decode(key, validate=True).partition(b":")
    except ValueError:
        raise PetError(_KEY_ERROR) from None
    if not identifier or not secret:
        raise PetError(_KEY_ERROR)
    with _post(
        client,
        _OAUTH_URL,
        headers={"Authorization": f"Basic {key}", "RqUID": str(uuid4())},
        data={"scope": "GIGACHAT_API_PERS"},
        timeout=15.0,
    ) as response:
        if response.status_code == 400:
            raise PetError(_KEY_ERROR)
        token = _read(response).get("access_token")
    if (
        not isinstance(token, str)
        or not token
        or not token.isascii()
        or not token.isprintable()
        or " " in token
    ):
        raise PetError(_INVALID)
    return token


def check_key(key: str) -> None:
    with _client() as client:
        _token(client, key)


def _finish(reason: object) -> None:
    if reason == "length":
        raise PetError("GigaChat не закончил ответ. Разделите документ на части.")
    if reason != "stop":
        raise PetError("GigaChat прервал анализ. Попробуйте другой документ.")


def _streamed(response: httpx.Response, progress: Callable[[int], None] | None) -> str:
    parts: list[str] = []
    count = 0
    finished = False
    for line in response_lines(response):
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            if not finished:
                raise PetError(_INVALID)
            return "".join(parts)
        frame = json.loads(data)
        if not isinstance(frame, dict) or "error" in frame or finished:
            raise PetError(_INVALID)
        choice = frame["choices"][0]
        if not isinstance(choice, dict):
            raise PetError(_INVALID)
        delta = choice.get("delta", {})
        if not isinstance(delta, dict):
            raise PetError(_INVALID)
        content = delta.get("content", "")
        if not isinstance(content, str):
            raise PetError(_INVALID)
        if content:
            parts.append(content)
            count += len(content)
            if progress is not None:
                progress(count)
        if choice.get("finish_reason") is not None:
            _finish(choice["finish_reason"])
            finished = True
    raise GigaConnectionError("Связь с GigaChat прервалась.")


def analyze_document(
    document: str, settings: Settings, system: str, *, progress: Callable[[int], None] | None = None
) -> Analysis:
    return _completion(document, settings, system, Analysis, progress)


def answer_question(
    document: str, settings: Settings, system: str, *, study: bool = False
) -> Answer:
    return _completion(document, settings, system, Answer, None, study=study)


def _completion(
    document: str,
    settings: Settings,
    system: str,
    result: type[_Result],
    progress: Callable[[int], None] | None,
    *,
    study: bool = False,
) -> _Result:
    if settings.base_url.rstrip("/") != BASE_URL:
        raise PetError("Проверьте адрес GigaChat API.")
    fields = {
        name: {k: v for k, v in field.items() if k in {"type", "enum", "minLength"}}
        if field["type"] == "string"
        else {"type": "array", "items": {"type": "string"}}
        for name, field in result.model_json_schema()["properties"].items()
    }
    if result is Answer and not study:
        del fields["source"]
    schema = {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }
    payload: dict[str, object] = {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": document},
        ],
        "response_format": {"type": "json_schema", "schema": schema, "strict": True},
        "max_tokens": 4096 if len(document) > 40_000 and result is Analysis else 2048,
        "stream": True,
    }
    with _client() as client:
        token = _token(client, settings.api_key)
        with _post(
            client,
            f"{BASE_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "text/event-stream, application/json",
            },
            json_body=payload,
            timeout=150.0 if len(document) > 40_000 else 60.0,
        ) as response:
            if "text/event-stream" in response.headers.get("content-type", "").lower():
                _check(response)
                return result.model_validate_json(_streamed(response, progress))
            choices = _read(response).get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise PetError(_INVALID)
        choice = choices[0]
        _finish(choice.get("finish_reason"))
        return result.model_validate_json(choice["message"]["content"])
