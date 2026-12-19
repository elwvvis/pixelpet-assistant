from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTextEdit

from pixelpet.config import Settings
from pixelpet.errors import PetError
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.pet.sprites import load_frames
from pixelpet.services.report import as_text, sections
from pixelpet.ui.desktop import DesktopPet
from pixelpet.ui.panels import ConsentPanel, ResultPanel
from pixelpet.ui.session import Session

Wait = Callable[[Callable[[], bool]], None]
_COPY = Qt.DropAction.CopyAction
_LEFT = Qt.MouseButton.LeftButton
_NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def session(app: QApplication) -> Iterator[Session]:
    ui = Session(Settings(), demo=True)
    ui.pet.show()
    app.processEvents()
    yield ui
    ui.pet.close()
    ui.pet.deleteLater()
    app.processEvents()


def _drop(pet: DesktopPet, *urls: QUrl) -> None:
    mime = QMimeData()
    mime.setUrls(list(urls))
    actions = _COPY | Qt.DropAction.MoveAction
    point = QPointF(pet.rect().center())
    enter = QDragEnterEvent(point, actions, mime, _LEFT, _NONE)
    QApplication.sendEvent(pet, enter)
    assert enter.isAccepted() and enter.dropAction() == _COPY
    drop = QDropEvent(point, actions, mime, _LEFT, _NONE)
    QApplication.sendEvent(pet, drop)
    assert drop.isAccepted() and drop.dropAction() == _COPY


def test_transparent_pet_and_movement(session: Session, app: QApplication) -> None:
    pet = session.pet
    assert pet.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert pet.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert pet.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert pet.acceptDrops()
    image = pet.grab().toImage()
    assert image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(image.rect().center()).alpha() == 255
    origin = pet.pos()
    point = pet.rect().center()
    distance = QPoint(-55, -34)
    QTest.mousePress(pet, _LEFT, _NONE, point)
    local = point + distance
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(local),
        QPointF(pet.mapToGlobal(local)),
        Qt.MouseButton.NoButton,
        _LEFT,
        _NONE,
    )
    app.sendEvent(pet, move)
    QTest.mouseRelease(pet, _LEFT, _NONE, point)
    assert pet.pos() == origin + distance


def test_drag_demo_and_copy(session: Session, tmp_path: Path, wait_until: Wait) -> None:
    path = tmp_path / "Демо.txt"
    original = "План экскурсии по университету".encode()
    path.write_bytes(original)
    url = QUrl.fromLocalFile(str(path))
    states: list[State] = []
    flow = session.feeding
    flow.state_changed.connect(states.append)
    with patch("httpx.stream") as send:
        _drop(session.pet, url)
        wait_until(lambda: flow.state is State.EATING)
        _drop(session.pet, url)
        assert "занят" in session.notice.label.text()
        wait_until(lambda: flow.state is State.THINKING)
        wait_until(lambda: isinstance(session.panel, ResultPanel))
        assert isinstance(session.panel, ResultPanel)
        panel = session.panel
        text = panel.reader.toPlainText()
        assert "Демонстрационный" in text and original.decode() in text
        assert not panel.frameGeometry().intersects(session.pet.frameGeometry())
        with patch.object(QApplication, "clipboard") as clipboard:
            panel.copy.click()
            copied = clipboard.return_value.setText.call_args.args[0]
            assert "без обращения к LLM" in copied and original.decode() in copied
        QTest.keyClick(panel, Qt.Key.Key_Escape)
        assert session.panel is None
        wait_until(lambda: flow.state is State.IDLE)
        send.assert_not_called()
    assert states == [State.EATING, State.THINKING, State.HAPPY, State.IDLE]
    assert path.read_bytes() == original


def test_invalid_drops(session: Session, tmp_path: Path, wait_until: Wait) -> None:
    pet = session.pet
    url = QUrl.fromLocalFile(str(tmp_path / "movie.avi"))
    _drop(pet, url, url)
    assert "один файл" in session.notice.label.text()
    _drop(pet, QUrl("https://example.invalid/a.txt"))
    assert not session.feeding.busy
    assert session.feeding.state is State.ERROR
    _drop(pet, url)
    wait_until(lambda: session.feeding.state is State.ERROR)
    assert "PDF" in session.notice.label.text() and session.notice.isVisible()
    mime = QMimeData()
    mime.setUrls([url])
    enter = QDragEnterEvent(
        QPointF(pet.rect().center()), Qt.DropAction.MoveAction, mime, _LEFT, _NONE
    )
    QApplication.sendEvent(pet, enter)
    assert not enter.isAccepted()


def test_close_means_cancel(tmp_path: Path, wait_until: Wait) -> None:
    path = tmp_path / "заметки.md"
    path.write_text("Заметки", encoding="utf-8")
    settings = Settings("test-only", "https://example.invalid/v1", "demo-model")
    ui = Session(settings, demo=False)
    ui.pet.show()
    with patch("httpx.stream") as send:
        _drop(ui.pet, QUrl.fromLocalFile(str(path)))
        wait_until(lambda: isinstance(ui.panel, ConsentPanel))
        assert isinstance(ui.panel, ConsentPanel)
        details = ui.panel.findChild(QTextEdit, "details")
        assert details is not None
        assert (
            settings.base_url in details.toPlainText() and settings.model in details.toPlainText()
        )
        button = ui.panel.findChild(QPushButton, "close")
        assert button is not None
        button.click()
        assert ui.panel is None and not ui.feeding.busy
        assert ui.feeding.state is State.IDLE
        send.assert_not_called()
    ui.pet.close()
    ui.pet.deleteLater()


def test_report_safety_and_scrolling(session: Session, app: QApplication) -> None:
    title = '<img src="file:///ignored.png">'
    analysis = Analysis(title=title, tasks=["Длинная строка " * 35] * 8)
    panel = ResultPanel(
        session.pet, "Задачи.docx", session.clips[State.HAPPY][0], analysis, demo=False
    )
    panel.present()
    app.processEvents()
    assert title in panel.reader.toPlainText()
    assert panel.reader.verticalScrollBar().maximum() > 0
    assert [name for name, _ in sections(analysis)] == ["Тема документа", "Задачи и требования"]
    assert as_text(Analysis(summary="Текст"), demo=False) == "Краткое содержание\nТекст"
    panel.close()


def test_missing_sprites(app: QApplication, tmp_path: Path) -> None:
    with pytest.raises(PetError, match="assets/idle"):
        load_frames(tmp_path)


def test_error_stays_after_animation(session: Session, app: QApplication) -> None:
    session.feeding.feed([])
    assert session.notice.dismiss.isVisible()
    assert not session.notice._timer.isActive()
    session.feeding._reset.timeout.emit()
    app.processEvents()
    assert session.feeding.state is State.IDLE
    assert session.notice.isVisible()
    session.notice.dismiss.click()
    assert not session.notice.isVisible()
