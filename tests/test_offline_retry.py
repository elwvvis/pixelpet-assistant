from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from pixelpet.config import Settings
from pixelpet.errors import GigaConnectionError, PetError
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.ui.panels import ConsentPanel, ResultPanel
from pixelpet.ui.session import Session

Wait = Callable[[Callable[[], bool]], None]
_LOCAL = Settings("", "http://127.0.0.1:11435/api", "qwen3:1.7b")
_TEXT = "Встреча в библиотеке 7 апреля."
_REPORT = Analysis(title="Встреча")
_ERROR = "Нет связи с GigaChat."


@pytest.fixture
def ui(app: QApplication) -> Iterator[Session]:
    session = Session(_LOCAL, demo=False)
    session.use_key("test-only")
    session.pet.show()
    with patch("httpx.Client") as cloud, patch("httpx.stream") as local:
        yield session
        cloud.assert_not_called()
        local.assert_not_called()
    if session.panel is not None:
        session.panel.close()
    session.pet.close()
    session.pet.deleteLater()
    app.processEvents()


def _submit(ui: Session, path: Path, wait: Wait) -> None:
    path.write_text(_TEXT, encoding="utf-8")
    ui.feeding.feed([path])
    wait(lambda: ui.feeding.state is State.EATING)
    ui.feeding.animation_finished(State.EATING)
    _choose(ui, wait, "Отправить")


def _choose(ui: Session, wait: Wait, action: str) -> None:
    wait(lambda: isinstance(ui.panel, ConsentPanel))
    dialog = ui.panel
    assert isinstance(dialog, ConsentPanel)
    next(b for b in dialog.findChildren(QPushButton) if b.text() == action).click()


@pytest.mark.parametrize("action", ["Отмена", "Повторить", "На компьютере"])
def test_retry_choice(ui: Session, tmp_path: Path, wait_until: Wait, action: str) -> None:
    path = tmp_path / "Проект.txt"
    cloud = ui.feeding.settings
    with patch(
        "pixelpet.services.feeding.analyze", side_effect=[GigaConnectionError(_ERROR), _REPORT]
    ) as analyze:
        _submit(ui, path, wait_until)
        wait_until(lambda: isinstance(ui.panel, ConsentPanel))
        assert isinstance(ui.panel, ConsentPanel)
        assert any(_ERROR in label.text() for label in ui.panel.findChildren(QLabel))
        assert ui.feeding.busy and ui.feeding.state is State.ERROR
        assert not ui.feeding._clock.isActive()
        path.write_text("Изменения после первой отправки", encoding="utf-8")
        ui.feeding.feed([path])
        analyze.assert_called_once()
        _choose(ui, wait_until, action)
        wait_until(lambda: not ui.feeding.busy)
        assert ui.feeding.settings == cloud
        assert not ui.feeding._text and not ui.feeding.retry_reason
        if action == "Отмена":
            ui.feeding.confirm(True)
            analyze.assert_called_once()
            assert ui.panel is None and ui.feeding.recipient is None
            assert "отменён" in ui.notice.label.text()
        else:
            expected = cloud if action == "Повторить" else _LOCAL
            assert analyze.call_count == 2 and analyze.call_args.args == (_TEXT, expected)
            assert ui.feeding.recipient == expected
            assert isinstance(ui.panel, ResultPanel) and ui.panel.questions is not None
            assert (ui.panel.questions.on_device is not None) == (expected == cloud)


def test_no_local_service(ui: Session, tmp_path: Path, wait_until: Wait) -> None:
    ui.local = None
    with patch(
        "pixelpet.services.feeding.analyze", side_effect=GigaConnectionError(_ERROR)
    ) as analyze:
        _submit(ui, tmp_path / "Текст.txt", wait_until)
        _choose(ui, wait_until, "Повторить")
        wait_until(lambda: isinstance(ui.panel, ConsentPanel))
        assert isinstance(ui.panel, ConsentPanel)
        assert all(b.text() != "На компьютере" for b in ui.panel.findChildren(QPushButton))
        ui.panel.close()
        assert not ui.feeding.busy and not ui.feeding._text
        assert analyze.call_count == 2


def test_no_retry_for_key_error(ui: Session, tmp_path: Path, wait_until: Wait) -> None:
    with patch("pixelpet.services.feeding.analyze", side_effect=PetError("Неверный ключ")):
        _submit(ui, tmp_path / "Текст.txt", wait_until)
        wait_until(lambda: not ui.feeding.busy)
    assert ui.panel is None and ui.feeding.recipient is None
    assert "Неверный ключ" in ui.notice.label.text()


def test_question_switch_for_one_reply(ui: Session, tmp_path: Path, wait_until: Wait) -> None:
    with patch("pixelpet.services.feeding.analyze", return_value=_REPORT):
        _submit(ui, tmp_path / "Новый.txt", wait_until)
        wait_until(lambda: isinstance(ui.panel, ResultPanel))
    report = ui.panel
    assert isinstance(report, ResultPanel)
    report.ask.click()
    page = report.questions
    assert page is not None and page.on_device is not None
    cloud = ui.feeding.settings
    assert not page.on_device.isEnabled()
    with patch(
        "pixelpet.services.feeding.ask_document",
        side_effect=[GigaConnectionError(_ERROR), "7 апреля", "В библиотеке"],
    ) as ask:
        page.entry.setPlainText("Когда встреча?")
        page.send.click()
        assert not page.on_device.isEnabled()
        wait_until(lambda: not ui.feeding.busy)
        assert page.entry.toPlainText() == "Когда встреча?" and _ERROR in page.status.text()
        assert page.on_device.isEnabled() and page.send.isEnabled()
        page.on_device.click()
        assert not page.send.isEnabled()
        wait_until(lambda: not ui.feeding.busy)
        assert "На компьютере" in page.history.toPlainText()
        assert "7 апреля" in page.history.toPlainText()
        assert ui.feeding.recipient == cloud
        page.entry.setPlainText("А где?")
        page.send.click()
        wait_until(lambda: not ui.feeding.busy)
        assert [c.args for c in ask.call_args_list] == [
            (_TEXT, "Когда встреча?", cloud),
            (_TEXT, "Когда встреча?", _LOCAL),
            (_TEXT, "А где?", cloud),
        ]
        assert "В библиотеке" in page.history.toPlainText()
