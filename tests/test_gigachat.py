import base64
import json
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from unittest.mock import patch
from uuid import UUID

import httpx
import pytest

from pixelpet.config import Settings
from pixelpet.errors import GigaConnectionError, PetError
from pixelpet.llm import analyze, ask_document, gigachat
from pixelpet.llm.giga_tls import tls_context
from pixelpet.models import Analysis

_KEY = base64.b64encode(b"example:mock").decode()
_SETTINGS = Settings(_KEY, gigachat.BASE_URL, gigachat.MODEL)
_DOCUMENT = json.dumps({"document": "private"})


@contextmanager
def _mock_api(*responses: httpx.Response | httpx.HTTPError) -> Iterator[list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        response = responses[len(calls) - 1]
        if isinstance(response, httpx.HTTPError):
            raise response
        return response

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    factory = partial(httpx.Client, transport=httpx.MockTransport(handle))
    with (
        patch.object(gigachat, "tls_context", return_value=context),
        patch.object(httpx, "Client", side_effect=factory) as client,
    ):
        yield calls
        if calls:
            options = client.call_args.kwargs
            assert options["verify"] is context
            assert options["follow_redirects"] is False
            assert options["trust_env"] is False


def _oauth() -> httpx.Response:
    return httpx.Response(200, json={"access_token": "mock-token"})


def test_check_key() -> None:
    with _mock_api(_oauth(), _oauth()) as calls:
        gigachat.check_key(_KEY)
        gigachat.check_key(_KEY)
    assert len(calls) == 2
    assert calls[0].headers["RqUID"] != calls[1].headers["RqUID"]
    for request in calls:
        assert request.method == "POST"
        assert str(request.url) == "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
        assert request.headers["Authorization"] == f"Basic {_KEY}"
        assert UUID(request.headers["RqUID"]).version == 4
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
        assert request.content == b"scope=GIGACHAT_API_PERS"


def test_organized_result() -> None:
    result = Analysis(title="Проект", tasks=["Подготовить отчёт"])
    choice = {"finish_reason": "stop", "message": {"content": result.model_dump_json()}}
    with _mock_api(_oauth(), httpx.Response(200, json={"choices": [choice]})) as calls:
        assert gigachat.analyze_document(_DOCUMENT, _SETTINGS, "Правила") == result
    auth, chat = calls
    assert b"private" not in auth.content
    assert str(chat.url) == "https://api.giga.chat/v1/chat/completions"
    assert chat.headers["Authorization"] == "Bearer mock-token"
    body = json.loads(chat.content)
    assert body["model"] == "GigaChat-2-Pro"
    assert body["messages"] == [
        {"role": "system", "content": "Правила"},
        {"role": "user", "content": _DOCUMENT},
    ]
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["strict"] is True
    assert set(fmt["schema"]["required"]) == set(Analysis.model_fields)
    assert "maxLength" not in json.dumps(fmt)
    assert body["stream"] is True


def _event(content: str, reason: str | None = None) -> bytes:
    data = {"choices": [{"delta": {"content": content}, "finish_reason": reason}]}
    return b"data: " + json.dumps(data, ensure_ascii=False).encode() + b"\r\n\r\n"


def test_streamed_report() -> None:
    result = Analysis(title="Проект", summary="Обзор", tasks=["Подготовить отчёт."])
    data = result.model_dump_json()
    stream = _event(data[:15]) + _event(data[15:], "stop") + b"data: [DONE]\n\n"
    split = stream.index("П".encode()) + 1
    response = httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream; charset=utf-8"},
        content=iter((stream[:split], stream[split:])),
    )
    counts: list[int] = []
    with _mock_api(_oauth(), response) as calls:
        assert analyze("private", _SETTINGS, progress=counts.append) == result
    assert counts == [15, len(data)]
    messages = json.loads(calls[1].content)["messages"]
    assert "подробный" in messages[0]["content"]
    assert json.loads(messages[1]["content"]) == {"document": "private"}


def test_streamed_question() -> None:
    doc = "Я" * 199_990 + "Конец 9734"
    response = httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        content=_event('{"answer":"Код ') + _event('9734."}', "stop") + b"data: [DONE]\n\n",
    )
    with _mock_api(_oauth(), response) as calls:
        assert ask_document(doc, "Какой код?", _SETTINGS) == "Код 9734."
    auth, chat = calls
    assert b"9734" not in auth.content
    body = json.loads(chat.content)
    assert body["response_format"]["schema"]["required"] == ["answer"]
    fields = body["response_format"]["schema"]["properties"]
    assert fields["answer"]["minLength"] == 1
    assert json.loads(body["messages"][1]["content"]) == {
        "document": doc,
        "question": "Какой код?",
    }


@pytest.mark.parametrize(
    "stream",
    [
        _event('{"title":"Тема"}', "stop"),
        _event('{"title":"Тема"}') + b"data: [DONE]\n",
        _event("private", "length") + b"data: [DONE]\n",
        b'data: {"error": "private"}\n\n',
        _event(json.dumps({"title": "a" * 301}), "stop") + b"data: [DONE]\n",
        b"data: " + b"a" * (256 * 1024),
    ],
)
def test_bad_stream(stream: bytes) -> None:
    response = httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=stream)
    with _mock_api(_oauth(), response), pytest.raises(PetError) as error:
        analyze("private", _SETTINGS)
    assert "private" not in str(error.value)


def test_study_answer_schema() -> None:
    content = json.dumps({"source": "справка", "answer": "Середина упорядоченного ряда."})
    choice = {"finish_reason": "stop", "message": {"content": content}}
    with _mock_api(_oauth(), httpx.Response(200, json={"choices": [choice]})) as calls:
        result = ask_document("Обсудите медиану.", "Что такое медиана?", _SETTINGS)
    fields = json.loads(calls[1].content)["response_format"]["schema"]["properties"]
    assert fields["source"]["enum"] == ["документ", "справка"]
    assert result.startswith("Справка вне документа")


def test_certificate() -> None:
    context = tls_context()
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    with patch("pathlib.Path.read_text", return_value="broken"), pytest.raises(PetError):
        tls_context()


def test_invalid_key() -> None:
    with _mock_api() as calls, pytest.raises(PetError):
        gigachat.check_key("invalid!")
    assert not calls


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401, text="private"),
        httpx.Response(307, headers={"Location": "https://example.invalid"}),
        httpx.Response(200, json={"access_token": "bad\nvalue"}),
        httpx.ConnectError("private"),
    ],
)
def test_auth_error(reply: httpx.Response | httpx.HTTPError) -> None:
    with _mock_api(reply) as calls, pytest.raises(PetError) as error:
        gigachat.analyze_document(_DOCUMENT, _SETTINGS, "Правила")
    assert len(calls) == 1
    assert "private" not in str(error.value) and _KEY not in str(error.value)


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(402, text="private"),
        httpx.Response(422),
        httpx.Response(429),
        httpx.Response(200, content=b"x" * (256 * 1024 + 1)),
        httpx.Response(200, json={"choices": [{"finish_reason": "length"}]}),
        httpx.Response(200, json={"choices": [{"finish_reason": "blacklist"}]}),
        httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}
        ),
        httpx.ReadTimeout("private"),
    ],
)
def test_chat_error(reply: httpx.Response | httpx.HTTPError) -> None:
    with _mock_api(_oauth(), reply) as calls, pytest.raises(PetError) as error:
        gigachat.analyze_document(_DOCUMENT, _SETTINGS, "Правила")
    assert len(calls) == 2
    assert "private" not in str(error.value) and "mock-token" not in str(error.value)


def test_retry_before_sending() -> None:
    timeout = httpx.ConnectTimeout("private")
    choice = {"finish_reason": "stop", "message": {"content": '{"answer":"20 июня."}'}}
    reply = httpx.Response(200, json={"choices": [choice]})
    with _mock_api(timeout, _oauth(), timeout, timeout, reply) as calls:
        assert ask_document("private", "Когда сдавать?", _SETTINGS) == "20 июня."
    assert len(calls) == 5
    assert all(b"private" not in req.content for req in calls[:2])
    assert all(req.headers["Authorization"] == "Bearer mock-token" for req in calls[2:])
    assert [req.extensions["timeout"]["connect"] for req in calls[2:]] == [4, 6, 10]


@pytest.mark.parametrize("auth", [True, False])
def test_connect_limit(auth: bool) -> None:
    failures: list[httpx.Response | httpx.HTTPError] = [httpx.ConnectTimeout("private")] * 3
    if not auth:
        failures.insert(0, _oauth())
    with _mock_api(*failures) as calls, pytest.raises(GigaConnectionError) as caught:
        analyze("private", _SETTINGS)
    assert len(calls) == len(failures)
    assert ("авторизации" if auth else "модели") in str(caught.value)
    assert "private" not in str(caught.value) and _KEY not in str(caught.value)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.WriteTimeout("private"),
        httpx.ReadTimeout("private"),
        httpx.Response(503, text="private"),
        httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=_event("a")),
    ],
)
def test_no_resending_document(failure: httpx.Response | httpx.HTTPError) -> None:
    with _mock_api(_oauth(), failure) as calls, pytest.raises(GigaConnectionError) as caught:
        analyze("private", _SETTINGS)
    assert len(calls) == 2
    assert "private" not in str(caught.value)
