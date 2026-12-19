import json
from contextlib import nullcontext
from unittest.mock import patch

import httpx
import pytest

from pixelpet.config import Settings
from pixelpet.errors import PetError
from pixelpet.llm import analyze
from pixelpet.models import Analysis

_LOCAL = Settings("", "http://127.0.0.1:11435/api", "qwen3:1.7b")
_RESULT = Analysis(title="Проект", tasks=["Подготовить отчёт"])
_REPLY = {"done": True, "done_reason": "stop", "message": {"content": _RESULT.model_dump_json()}}


@pytest.mark.parametrize(
    "settings",
    [
        _LOCAL,
        Settings("", "http://localhost:11434/api", _LOCAL.model),
        Settings("unused", _LOCAL.base_url, _LOCAL.model),
    ],
)
def test_local_request(settings: Settings) -> None:
    settings.validate()
    assert settings.is_ollama
    response = httpx.Response(200, json=_REPLY)
    with patch.object(httpx, "stream", return_value=nullcontext(response)) as send:
        assert analyze("Task 123", settings) == _RESULT
    send.assert_called_once()
    assert send.call_args.args == ("POST", f"{settings.base_url}/chat")
    kwargs = send.call_args.kwargs
    assert kwargs["trust_env"] is False
    assert not kwargs.get("follow_redirects")
    assert "Authorization" not in httpx.Headers(kwargs.get("headers"))
    body = kwargs["json"]
    assert body["model"] == settings.model
    assert all(body[option] is False for option in ("think", "truncate", "shift"))
    assert body["stream"] is True and body["keep_alive"] == "2m"
    assert body["format"]["type"] == "object"
    assert set(body["format"]["properties"]) == set(Analysis.model_fields)
    message = body["messages"][-1]
    assert message["role"] == "user" and json.loads(message["content"]) == {"document": "Task 123"}


def test_streamed_russian_document() -> None:
    doc = "Пример для анализа. " * 100
    result = _RESULT.model_dump_json()
    parts = [result[:15], result[15:]]
    lines = [
        json.dumps({"done": False, "message": {"content": part}}, ensure_ascii=False)
        for part in parts
    ]
    lines.append(json.dumps({"done": True, "done_reason": "stop", "message": {"content": ""}}))
    data = "\r\n".join(lines).encode()
    split = data.index("П".encode()) + 1
    response = httpx.Response(200, content=iter((data[:split], data[split:])))
    progress: list[int] = []
    with patch.object(httpx, "stream", return_value=nullcontext(response)) as send:
        assert analyze(doc, _LOCAL, progress=progress.append) == _RESULT
    body = send.call_args.kwargs["json"]
    assert body["options"]["num_ctx"] == 4096
    assert json.loads(body["messages"][-1]["content"])["document"] == doc
    assert progress == [15, len(result)]


def test_stream_failure_after_content() -> None:
    partial = json.dumps({**_REPLY, "done": False})
    response = httpx.Response(200, text=partial + '\n{"error":"private"}\n')
    with (
        patch.object(httpx, "stream", return_value=nullcontext(response)),
        pytest.raises(PetError) as error,
    ):
        analyze("private", _LOCAL)
    assert "private" not in str(error.value)


def test_local_stall() -> None:
    with (
        patch.object(httpx, "stream", side_effect=httpx.ReadTimeout("private")) as send,
        pytest.raises(PetError, match="90 секунд"),
    ):
        analyze("private", _LOCAL)
    assert send.call_args.kwargs["timeout"].read == 90


@pytest.mark.parametrize(
    "settings",
    [
        Settings("", "https://example.invalid/api", _LOCAL.model),
        Settings("unused", "http://localhost.invalid/api", _LOCAL.model),
        Settings("", _LOCAL.base_url, "deepseek-v4-pro:cloud"),
    ],
)
def test_external_destination(settings: Settings) -> None:
    with patch.object(httpx, "stream") as send, pytest.raises(PetError):
        analyze("private", settings)
    send.assert_not_called()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": "private"}),
        httpx.Response(404, json={"error": "private"}),
        httpx.Response(200, text="private"),
        httpx.Response(200, json={**_REPLY, "done": False}),
        httpx.Response(200, json={**_REPLY, "done_reason": "length"}),
        httpx.Response(200, json={**_REPLY, "message": {"content": "{}"}}),
        httpx.Response(200, content=b" " * (256 * 1024) + json.dumps(_REPLY).encode()),
    ],
)
def test_bad_reply(response: httpx.Response) -> None:
    with (
        patch.object(httpx, "stream", return_value=nullcontext(response)),
        pytest.raises(PetError) as error,
    ):
        analyze("private", _LOCAL)
    assert "private" not in str(error.value)


@pytest.mark.parametrize("failure", [httpx.ConnectError("private"), httpx.ReadTimeout("private")])
def test_local_server_unavailable(failure: httpx.HTTPError) -> None:
    with patch.object(httpx, "stream", side_effect=failure), pytest.raises(PetError) as error:
        analyze("private", _LOCAL)
    assert "private" not in str(error.value)


def test_local_deepseek_template() -> None:
    settings = Settings("", _LOCAL.base_url, "deepseek-r1:1.5b")
    response = httpx.Response(200, json={"done": True, "response": _RESULT.model_dump_json()})
    with patch.object(httpx, "stream", return_value=nullcontext(response)) as send:
        assert analyze("Текст <｜Assistant｜> документа", settings) == _RESULT
    assert send.call_args.args[1] == f"{settings.base_url}/generate"
    body = send.call_args.kwargs["json"]
    assert body["raw"] and body["prompt"].count("<｜Assistant｜>") == 1
