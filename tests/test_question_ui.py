from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from pixelpet.config import Settings
from pixelpet.errors import PetError
from pixelpet.llm import MAX_QUESTION_CHARS
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.ui.panels import ConsentPanel, ResultPanel
from pixelpet.ui.session import Session

Wait = Callable[[Callable[[], bool]], None]
_LOCAL = Settings("", "http://127.0.0.1:11435/api", "qwen3:1.7b")
_CONTENT = "Материалы к экзамену. Код аудитории С-134."
_REPORT = Analysis(title="Экзамен", summary="Сроки и порядок сдачи.")


@pytest.fixture
def ui(app: QApplication) -> Iterator[Session]:
    session = Session(_LOCAL, demo=False)
    session.use_key("test-only")
    session.pet.show()
    with patch("pixelpet.services.feeding.analyze", return_value=_REPORT):
        yield session
    if session.panel is not None:
        session.panel.close()
    session.pet.close()
    session.pet.deleteLater()
    app.processEvents()


def _open(ui: Session, path: Path, wait: Wait, *, offline: bool = False) -> ResultPanel:
    ui.feeding.feed([path])
    wait(lambda: ui.feeding.state is State.EATING)
    ui.feeding.animation_finished(State.EATING)
    wait(lambda: isinstance(ui.panel, ConsentPanel))
    consent = ui.panel
    assert isinstance(consent, ConsentPanel)
    action = "На компьютере" if offline else "Отправить"
    next(b for b in consent.findChildren(QPushButton) if b.text() == action).click()
    wait(lambda: isinstance(ui.panel, ResultPanel))
    report = ui.panel
    assert isinstance(report, ResultPanel)
    report.ask.click()
    return report


@pytest.mark.parametrize("offline", [True, False])
def test_questions_keep_source_and_recipient(
    ui: Session, wait_until: Wait, tmp_path: Path, offline: bool
) -> None:
    path = tmp_path / "Экзамен.txt"
    path.write_text(_CONTENT, encoding="utf-8")
    with patch("pixelpet.services.feeding.ask_document", return_value="<b>С-134</b>") as ask:
        panel = _open(ui, path, wait_until, offline=offline)
        page = panel.questions
        assert page is not None and page.isVisible()
        assert ("GigaChat" in page.status.text()) is not offline
        assert not page.send.isEnabled()
        page.entry.setPlainText("а" * (MAX_QUESTION_CHARS + 1))
        assert not page.send.isEnabled()
        path.write_text("Новый файл", encoding="utf-8")
        page.entry.setPlainText("  Где экзамен?  ")
        ask.assert_not_called()
        assert page.send.isEnabled()
        page.send.click()
        wait_until(lambda: not ui.feeding.busy)
        ask.assert_called_once_with(
            _CONTENT, "Где экзамен?", _LOCAL if offline else ui.feeding.settings
        )
        assert "<b>С-134</b>" in page.history.toPlainText()
        with patch.object(QApplication, "clipboard") as clipboard:
            page.copy.click()
            clipboard.return_value.setText.assert_called_once_with("<b>С-134</b>")
        page.back.click()
        assert panel.reader.isVisible() and _REPORT.summary in panel.reader.toPlainText()
        panel.ask.click()
        assert "Где экзамен?" in page.history.toPlainText()
        page.entry.setPlainText("Что принести?")
        QTest.keyClick(page.entry, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        wait_until(lambda: ask.call_count == 2 and not ui.feeding.busy)
        assert page.history.toPlainText().count("С-134") == 2
        panel.close()
        assert ui.feeding.recipient is None


def test_retry_question(ui: Session, wait_until: Wait, tmp_path: Path) -> None:
    path = tmp_path / "Файл.txt"
    path.write_text(_CONTENT, encoding="utf-8")
    panel = _open(ui, path, wait_until)
    page = panel.questions
    assert page is not None
    with patch("pixelpet.services.feeding.ask_document", side_effect=[PetError("Сбой"), "С-134"]):
        page.entry.setPlainText("Где?")
        page.send.click()
        wait_until(lambda: not ui.feeding.busy)
        assert "Сбой" in page.status.text()
        assert page.entry.toPlainText() == "Где?" and page.send.isEnabled()
        page.send.click()
        wait_until(lambda: not ui.feeding.busy)
        assert "С-134" in page.history.toPlainText() and not page.entry.toPlainText()


def test_close_during_question(ui: Session, tmp_path: Path, wait_until: Wait) -> None:
    start, release, replied = Event(), Event(), Event()
    ui.feeding._reply.connect(lambda *_: replied.set())

    def blocked(text: str, question: str, settings: Settings) -> str:
        start.set()
        release.wait(5)
        return "Ответ первого документа"

    path = tmp_path / "Первый.txt"
    path.write_text(_CONTENT, encoding="utf-8")
    first = _open(ui, path, wait_until)
    assert first.questions is not None
    with patch("pixelpet.services.feeding.ask_document", side_effect=blocked) as ask:
        try:
            first.questions.entry.setPlainText("Где?")
            first.questions.send.click()
            wait_until(start.is_set)
            assert not first.questions.send.isEnabled()
            first.questions.send.click()
            ask.assert_called_once()
            first.close()
            assert not ui.feeding.busy and ui.feeding.recipient is None
            other = tmp_path / "Второй.txt"
            other.write_text("Новый документ.", encoding="utf-8")
            second = _open(ui, other, wait_until)
        finally:
            release.set()
        wait_until(replied.is_set)
        assert second.questions is not None and not second.questions.history.toPlainText()
        assert not ui.feeding.busy and ui.panel is second
