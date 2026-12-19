import json
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from pathlib import Path
from threading import Event, Thread, current_thread
from unittest.mock import MagicMock, patch

import httpx
import pytest
from PySide6.QtWidgets import QApplication

from pixelpet.config import Settings
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.services.feeding import Feeding

Wait = Callable[[Callable[[], bool]], None]
_SETTINGS = Settings("test-only", "https://example.invalid/v1", "test-model")
_TEXT = "Подготовить отчёт к пятнице."
_RESULT = Analysis(title="Отчёт", tasks=[_TEXT])


@pytest.fixture
def document(tmp_path: Path) -> Path:
    path = tmp_path / "Задание.txt"
    path.write_text(_TEXT, encoding="utf-8")
    return path


@pytest.fixture
def send() -> Iterator[MagicMock]:
    response = httpx.Response(
        200, json={"choices": [{"message": {"content": _RESULT.model_dump_json()}}]}
    )
    with patch.object(httpx, "stream", return_value=nullcontext(response)) as request:
        yield request


def test_full_cycle(app: QApplication, wait_until: Wait, document: Path, send: MagicMock) -> None:
    flow = Feeding(_SETTINGS, demo=False)
    states: list[State] = []
    requests: list[tuple[str, int]] = []
    results: list[tuple[str, Analysis]] = []
    read_finished = Event()
    flow._parsed.connect(lambda _: read_finished.set())
    flow.state_changed.connect(states.append)
    flow.consent_requested.connect(lambda name, count: requests.append((name, count)))
    flow.completed.connect(lambda name, result: results.append((name, result)))

    assert (flow.state, flow.busy) == (State.IDLE, False)
    flow.feed([document])
    assert (flow.state, flow.busy) == (State.IDLE, True)
    wait_until(lambda: flow.state is State.EATING)
    wait_until(read_finished.is_set)
    app.processEvents()
    assert (flow.state, flow.busy) == (State.EATING, True)
    assert not requests
    flow.confirm(True)
    flow.animation_finished(State.EATING)
    wait_until(lambda: bool(requests))
    assert requests == [(document.name, len(_TEXT))]
    assert (flow.state, flow.busy) == (State.THINKING, True)
    send.assert_not_called()

    flow.confirm(True)
    assert flow._clock.isActive()
    flow.confirm(True)
    wait_until(lambda: bool(results))
    assert not flow._clock.isActive()
    send.assert_called_once()
    payload = send.call_args.kwargs["json"]["messages"][-1]["content"]
    assert json.loads(payload) == {"document": _TEXT}
    assert results == [(document.name, _RESULT)]
    assert (flow.state, flow.busy) == (State.HAPPY, False)
    flow.animation_finished(State.HAPPY)
    assert states == [State.EATING, State.THINKING, State.HAPPY, State.IDLE]
    assert document.read_bytes() == _TEXT.encode()


def test_slow_extraction_and_cancellation(
    app: QApplication, wait_until: Wait, document: Path, send: MagicMock
) -> None:
    flow = Feeding(_SETTINGS, demo=False)
    requests: list[tuple[str, int]] = []
    notices: list[str] = []
    flow.consent_requested.connect(lambda name, count: requests.append((name, count)))
    flow.notice.connect(notices.append)
    started, release = Event(), Event()

    def slow_read(path: Path) -> str:
        started.set()
        if not release.wait(5):
            raise TimeoutError
        return path.read_text(encoding="utf-8")

    with patch("pixelpet.services.feeding.extract_text", side_effect=slow_read) as read:
        try:
            flow.feed([document])
            flow.feed([document.with_name("Второй.txt")])
            assert len(notices) == 1 and "занят" in notices[0]
            wait_until(started.is_set)
            flow.animation_finished(State.EATING)
            flow.feed([document.with_name("Другой.txt")])
            assert (flow.state, flow.busy) == (State.THINKING, True)
            assert len(notices) == 2 and "занят" in notices[-1] and not requests
        finally:
            release.set()
        wait_until(lambda: bool(requests))
        read.assert_called_once_with(document)
    assert requests == [(document.name, len(_TEXT))]
    flow.confirm(False)
    flow.confirm(True)
    app.processEvents()
    assert flow.state is State.IDLE and not flow.busy
    assert "отменена" in notices[-1]
    send.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "message"),
    [(httpx.ConnectError("private"), "интернет"), (httpx.ReadTimeout("private"), "время ожидания")],
)
def test_retry_after_network_error(
    wait_until: Wait, document: Path, send: MagicMock, failure: httpx.HTTPError, message: str
) -> None:
    flow = Feeding(_SETTINGS, demo=False)
    requests: list[str] = []
    notices: list[str] = []
    flow.consent_requested.connect(lambda name, count: requests.append(name))
    flow.notice.connect(notices.append)
    send.side_effect = [failure, send.return_value]

    def approve(attempt: int) -> None:
        flow.feed([document])
        wait_until(lambda: flow.state is State.EATING)
        flow.animation_finished(State.EATING)
        wait_until(lambda: len(requests) == attempt)
        assert send.call_count == attempt - 1
        flow.confirm(True)

    approve(1)
    wait_until(lambda: flow.state is State.ERROR)
    assert not flow.busy
    assert not flow._clock.isActive()
    assert message in notices[-1] and "private" not in notices[-1]
    approve(2)
    wait_until(lambda: flow.state is State.HAPPY)
    assert not flow.busy and send.call_count == 2


def test_missing_key_after_reading(document: Path, wait_until: Wait, send: MagicMock) -> None:
    flow = Feeding(Settings(), demo=False)
    errors: list[str] = []
    flow.notice.connect(errors.append)
    flow.feed([document])
    wait_until(lambda: flow.state is State.EATING)
    flow.animation_finished(State.EATING)
    wait_until(lambda: flow.state is State.ERROR)
    assert not flow.busy and "LLM_API_KEY" in errors[-1]
    send.assert_not_called()


def test_quit_during_read(app: QApplication, document: Path, wait_until: Wait) -> None:
    flow = Feeding(_SETTINGS, demo=False)
    workers: list[Thread] = []
    release = Event()
    received: list[str] = []
    flow._parsed.connect(received.append)

    def blocked_read(path: Path) -> str:
        workers.append(current_thread())
        release.wait(5)
        return path.read_text(encoding="utf-8")

    with patch("pixelpet.services.feeding.extract_text", side_effect=blocked_read):
        try:
            flow.feed([document])
            wait_until(lambda: bool(workers))
            flow._shutdown()
        finally:
            release.set()
        workers[0].join(3)
    app.processEvents()
    assert not workers[0].is_alive() and not received


def test_local_progress_then_timeout(wait_until: Wait, document: Path) -> None:
    settings = Settings("", "http://127.0.0.1:11435/api", "qwen3:1.7b")
    flow = Feeding(settings, demo=False)
    notices: list[str] = []
    flow.notice.connect(notices.append)
    flow.consent_requested.connect(lambda *_: flow.confirm(True))
    release = Event()

    def chunks() -> Iterator[bytes]:
        yield b'{"done":false,"message":{"content":"private"}}\n'
        release.wait(5)
        raise httpx.ReadTimeout("private")

    response = httpx.Response(200, content=chunks())
    with patch.object(httpx, "stream", return_value=nullcontext(response)):
        try:
            flow.feed([document])
            wait_until(lambda: flow.state is State.EATING)
            flow.animation_finished(State.EATING)
            wait_until(lambda: any("Получено 7" in n for n in notices))
            assert flow.busy and flow.state is State.THINKING
        finally:
            release.set()
        wait_until(lambda: flow.state is State.ERROR)
    assert "90 секунд" in notices[-1]
    assert all("private" not in n for n in notices)
    assert not flow._clock.isActive() and not flow.busy
