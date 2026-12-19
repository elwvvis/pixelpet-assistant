from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QContextMenuEvent,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QMouseEvent,
    QMoveEvent,
    QPainter,
    QPaintEvent,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QWidget

from pixelpet.pet import State
from pixelpet.pet.sprites import FRAME_MS, FRAME_SIZE, SCALE
from pixelpet.ui.geometry import available, fit


class DesktopPet(QWidget):
    dropped = Signal(object)
    animation_finished = Signal(object)
    moved = Signal()
    configure = Signal()

    def __init__(self, clips: dict[State, list[QPixmap]], *, allow_setup: bool = True) -> None:
        flags = Qt.WindowType
        super().__init__(None, flags.Tool | flags.FramelessWindowHint | flags.WindowStaysOnTopHint)
        self.setWindowTitle("PixelPet AI")
        self.setWindowIcon(QIcon(clips[State.IDLE][0]))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAcceptDrops(True)
        self.setFixedSize(FRAME_SIZE * SCALE, FRAME_SIZE * SCALE)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Перетащите на меня документ · Правая кнопка открывает меню")
        self._clips = clips
        self._allow_setup = allow_setup
        self._offset: QPoint | None = None
        self._state = State.IDLE
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.play(State.IDLE)
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.bottomRight() - QPoint(self.width() + 40, self.height() + 18))

    @Slot(object)
    def play(self, state: State) -> None:
        self._state = state
        self._frame = 0
        self._timer.start(FRAME_MS)
        self.update()

    @Slot()
    def _tick(self) -> None:
        count = len(self._clips[self._state])
        if self._frame + 1 == count and self._state in (State.EATING, State.HAPPY):
            self._timer.stop()
            self.animation_finished.emit(self._state)
            return
        self._frame = (self._frame + 1) % count
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            frame = self._clips[self._state][self._frame]
            painter.drawPixmap(self.rect(), frame)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = event.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            cursor = event.globalPosition().toPoint()
            self.move(fit(cursor - self._offset, available(cursor), self))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def moveEvent(self, event: QMoveEvent) -> None:
        self.moved.emit()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() and event.possibleActions() & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.possibleActions() & Qt.DropAction.CopyAction:
            event.ignore()
            return
        urls = event.mimeData().urls()
        paths = [Path(urls[0].toLocalFile())] if len(urls) == 1 and urls[0].isLocalFile() else []
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.dropped.emit(paths)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#fff9ef; color:#402a21; padding:5px; border:1px solid #bd8964; }"
            "QMenu::item { padding: 7px 18px; border-radius: 5px; }"
            "QMenu::item:selected { background: #f9dfbb; }"
        )
        choose = menu.addAction("Выбрать документ…")
        setup = menu.addAction("GigaChat…")
        setup.setVisible(self._allow_setup)
        leave = menu.addAction("Выход")
        action = menu.exec(event.globalPos())
        if action is choose:
            path, _ = QFileDialog.getOpenFileName(
                self, "Выберите документ", "", "Документы (*.pdf *.docx *.pptx *.txt *.md)"
            )
            if path:
                self.dropped.emit([Path(path)])
        elif action is setup:
            self.configure.emit()
        elif action is leave:
            QApplication.quit()
