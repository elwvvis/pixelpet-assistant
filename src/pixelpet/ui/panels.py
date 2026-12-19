from html import escape
from time import monotonic

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QKeySequence, QPixmap, QShortcut, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pixelpet.config import Settings
from pixelpet.llm import MAX_QUESTION_CHARS, gigachat
from pixelpet.models import Analysis
from pixelpet.services.report import as_text, sections
from pixelpet.ui.geometry import available, beside
from pixelpet.ui.style import STYLE

_FLAGS = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint


def _label(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _button(text: str, name: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(name)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _reader() -> QTextEdit:
    view = QTextEdit()
    view.setReadOnly(True)
    view.setAcceptRichText(False)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    view.setFrameShape(QFrame.Shape.NoFrame)
    view.document().setDocumentMargin(0)
    return view


class Notice(QWidget):
    def __init__(self, pet: QWidget) -> None:
        super().__init__(pet, _FLAGS | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(STYLE)
        self._pet = pet
        bubble = QFrame()
        bubble.setObjectName("bubble")
        self.label = _label("")
        self.label.setWordWrap(True)
        self.label.setFixedWidth(248)
        layout = QHBoxLayout(bubble)
        layout.setContentsMargins(15, 11, 15, 11)
        layout.addWidget(self.label)
        self.dismiss = _button("×", "close")
        self.dismiss.setAccessibleName("Закрыть сообщение")
        self.dismiss.setFixedSize(28, 28)
        self.dismiss.clicked.connect(self.hide)
        self.dismiss.hide()
        layout.addWidget(self.dismiss)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(bubble)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)

    @Slot(str)
    def display(self, message: str, *, persistent: bool = False) -> None:
        self._timer.stop()
        self.dismiss.setVisible(persistent)
        self.label.setText(message)
        self.adjustSize()
        beside(self, self._pet, above=True)
        self.show()
        if not persistent:
            self._timer.start(5800)


class Panel(QDialog):
    def __init__(self, pet: QWidget, name: str, icon: QPixmap, *, demo: bool = False) -> None:
        super().__init__(pet, _FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(STYLE)
        self._pet = pet
        self.area = available(pet.frameGeometry().center())
        self.setFixedWidth(min(454, self.area.width()))
        frame = QFrame()
        frame.setObjectName("card")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(48, 23, 18, 60))
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 4)
        frame.setGraphicsEffect(shadow)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 14)
        outer.addWidget(frame)
        self.content = QVBoxLayout(frame)
        self.content.setContentsMargins(20, 15, 20, 18)
        self.content.setSpacing(14)
        self._header(name, icon, demo)
        line = QFrame()
        line.setObjectName("line")
        line.setFixedHeight(1)
        self.content.addWidget(line)

    def _header(self, name: str, icon: QPixmap, demo: bool) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        cat = QLabel()
        ratio = self.devicePixelRatioF()
        icon = icon.scaled(round(48 * ratio), round(48 * ratio))
        icon.setDevicePixelRatio(ratio)
        cat.setPixmap(icon)
        row.addWidget(cat)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(_label("PixelPet AI", "brand"))
        filename = _label("", "filename")
        filename.ensurePolished()
        filename.setText(
            filename.fontMetrics().elidedText(
                name, Qt.TextElideMode.ElideMiddle, self.width() - 240
            )
        )
        titles.addWidget(filename)
        row.addLayout(titles, 1)
        if demo:
            row.addWidget(_label("Демо", "badge"), 0, Qt.AlignmentFlag.AlignVCenter)
        close = _button("×", "close")
        close.setFixedSize(28, 28)
        close.setAccessibleName("Закрыть")
        close.setToolTip("Закрыть (Esc)")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.content.addLayout(row)

    def present(self) -> None:
        beside(self, self._pet)
        self.show()
        self.raise_()
        self.activateWindow()


class ConsentPanel(Panel):
    def __init__(
        self,
        pet: QWidget,
        name: str,
        icon: QPixmap,
        count: int,
        settings: Settings,
        *,
        offline: Settings | None = None,
        retry_reason: str = "",
    ) -> None:
        super().__init__(pet, name, icon)
        local = settings.is_ollama
        self.picked_local = False
        cloud = settings.base_url == gigachat.BASE_URL
        self.setWindowTitle("PixelPet AI · Подтверждение анализа")
        question = "Разобрать на компьютере?" if local else "Отправить текст в LLM?"
        if retry_reason:
            question = "Повторить разбор?"
        elif cloud:
            question = "Отправить текст в GigaChat?"
        self.content.addWidget(_label(question, "question"))
        length = f"{count:,}".replace(",", " ")
        if retry_reason:
            note = _label(f"{retry_reason}\nПри повторе GigaChat получит текст ({length} симв.).")
        elif local:
            note = _label(
                f"Текст ({length} симв.) получит локальная Ollama. "
                "Первый запуск модели может занять больше времени."
            )
        elif cloud:
            note = _label(
                f"Сбер получит текст ({length} симв.) для подробного разбора. "
                "Не отправляйте чужие персональные данные и конфиденциальную информацию."
            )
        else:
            note = _label(
                f"Сервис получит текст документа ({length} симв.). "
                "Убедитесь, что этими данными можно делиться."
            )
        note.setWordWrap(True)
        self.content.addWidget(note)
        details = _reader()
        details.setObjectName("details")
        description = f"{settings.base_url}\nМодель · {settings.model}"
        if retry_reason and offline is not None and offline.is_ollama:
            description += f"\nНа компьютере · {offline.model}"
        details.setPlainText(description)
        self.content.addWidget(details)
        row = QHBoxLayout()
        cancel = _button("Отмена")
        cancel.clicked.connect(self.reject)
        cancel.setDefault(True)
        cancel.setFocus()
        send = _button("Разобрать" if local else "Отправить", "primary")
        if retry_reason:
            send.setText("Повторить")
        send.clicked.connect(self.accept)
        row.addWidget(cancel)
        if offline is not None and offline.is_ollama:
            on_device = _button("На компьютере")
            on_device.setToolTip(f"Без облака · {offline.model} · {offline.base_url}")
            on_device.clicked.connect(self._choose_local)
            row.addWidget(on_device)
        row.addWidget(send)
        self.content.addLayout(row)
        self.setFixedHeight(min(380 if cloud else 348, self.area.height()))

    @Slot()
    def _choose_local(self) -> None:
        self.picked_local = True
        self.accept()


def _report_html(analysis: Analysis) -> str:
    blocks = []
    for heading, body in sections(analysis):
        topic = heading == "Тема документа"
        color = "#a34b23" if topic else "#843f26"
        size = 21 if topic else 15
        weight = 700 if topic else 400
        text = escape(body).replace("\n", "<br>")
        blocks.append(
            f'<p style="font-size:14px; color:{color}; margin:0 6px 4px 0">'
            f"<b>{heading}</b></p>"
            f'<p style="font-size:{size}px; font-weight:{weight}; '
            f'line-height:132%; margin:0 10px 16px 0">{text}</p>'
        )
    return "".join(blocks)


class QuestionPage(QWidget):
    submitted = Signal(str)
    local_submitted = Signal(str)

    def __init__(self, recipient: Settings, *, offline: Settings | None = None) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        top = QHBoxLayout()
        self.back = _button("← К разбору")
        self.copy = _button("Копировать ответ")
        self.copy.setEnabled(False)
        self.copy.clicked.connect(self._copy)
        top.addWidget(self.back)
        top.addStretch()
        top.addWidget(self.copy)
        layout.addLayout(top)
        self.history = _reader()
        self.history.setAccessibleName("Вопросы и ответы по документу")
        self.history.setPlaceholderText("Например, что нужно сдать и к какому сроку?")
        layout.addWidget(self.history, 1)
        self.entry = QTextEdit()
        self.entry.setAcceptRichText(False)
        self.entry.setObjectName("questionInput")
        self.entry.setAccessibleName("Вопрос по файлу")
        self.entry.setPlaceholderText("Ваш вопрос по файлу…")
        self.entry.setFixedHeight(78)
        layout.addWidget(self.entry)
        if recipient.base_url != gigachat.BASE_URL or (offline and not offline.is_ollama):
            offline = None
        if recipient.is_ollama:
            self._hint = f"Вопрос и файл обрабатываются на компьютере · {recipient.model}"
        elif offline is not None:
            self._hint = (
                "«На компьютере» — без облака.\n"
                "Ctrl + Enter отправит вопрос и весь текст в GigaChat."
            )
        else:
            target = "GigaChat" if recipient.base_url == gigachat.BASE_URL else recipient.base_url
            self._hint = f"В {target} будут отправлены вопрос и весь текст документа."
        self.status = _label(self._hint, "filename")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.on_device: QPushButton | None = None
        self._picked_local = False
        caption = "Спросить на компьютере" if recipient.is_ollama else "Отправить вопрос"
        if offline is not None:
            self.on_device = _button("На компьютере")
            self.on_device.setToolTip(f"Без облака · {offline.model} · {offline.base_url}")
            self.on_device.setEnabled(False)
            self.on_device.clicked.connect(self._submit_local)
            actions.addWidget(self.on_device)
            caption = "В GigaChat"
        self.send = _button(caption, "primary")
        self.send.setToolTip("Ctrl + Enter")
        self.send.clicked.connect(self._submit)
        self.send.setEnabled(False)
        actions.addWidget(self.send)
        layout.addLayout(actions)
        self._last = ""
        self._started = 0.0
        self._clock = QTimer(self, interval=1000)
        self._clock.timeout.connect(self._progress)
        self.entry.textChanged.connect(self._validate)
        self.shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.entry)
        self.shortcut.activated.connect(self._submit)

    @Slot()
    def _validate(self) -> None:
        text = self.entry.toPlainText().strip()
        too_long = len(text) > MAX_QUESTION_CHARS
        self.status.setText(
            f"Сократите вопрос до {MAX_QUESTION_CHARS} символов." if too_long else self._hint
        )
        ready = bool(text) and not too_long and not self._clock.isActive()
        self.send.setEnabled(ready)
        if self.on_device is not None:
            self.on_device.setEnabled(ready)

    @Slot()
    def _submit(self) -> None:
        self._send_question(local=False)

    @Slot()
    def _submit_local(self) -> None:
        if self.on_device is not None:
            self._send_question(local=True)

    def _send_question(self, *, local: bool) -> None:
        if not self.send.isEnabled():
            return
        self._picked_local = local
        self.entry.setReadOnly(True)
        self.send.setEnabled(False)
        if self.on_device is not None:
            self.on_device.setEnabled(False)
        self._started = monotonic()
        self._clock.start()
        self._progress()
        signal = self.local_submitted if local else self.submitted
        signal.emit(self.entry.toPlainText().strip())

    @Slot()
    def _progress(self) -> None:
        message = "Ищу ответ на компьютере" if self._picked_local else "Ищу ответ в документе"
        self.status.setText(f"{message} · {int(monotonic() - self._started)} с")

    @Slot(str, str)
    def show_reply(self, answer: str, error: str) -> None:
        self._clock.stop()
        self.entry.setReadOnly(False)
        if error:
            self._validate()
            self.status.setText(error + "\n" + self._hint)
            return
        question = escape(self.entry.toPlainText().strip()).replace("\n", "<br>")
        body = escape(answer).replace("\n", "<br>")
        if self.on_device is not None:
            source = "На компьютере" if self._picked_local else "GigaChat"
            body = f'<span style="font-size:13px;color:#795c51">{source}</span><br>{body}'
        previous_end = self.history.document().characterCount() - 1
        self.history.append(
            f'<p style="color:#99471e"><b>{question}</b></p>'
            f'<p style="margin-top:5px;margin-bottom:16px">{body}</p>'
        )
        cursor = self.history.textCursor()
        cursor.setPosition(previous_end + 1 if previous_end else 0)
        self.history.setTextCursor(cursor)
        self.history.ensureCursorVisible()
        self._last = answer
        self.copy.setText("Копировать ответ")
        self.copy.setEnabled(True)
        self.entry.clear()
        if self.isVisible():
            self.entry.setFocus()

    @Slot()
    def _copy(self) -> None:
        QApplication.clipboard().setText(self._last)
        self.copy.setText("Скопировано")


class ResultPanel(Panel):
    def __init__(
        self,
        pet: QWidget,
        name: str,
        icon: QPixmap,
        result: Analysis,
        *,
        demo: bool,
        recipient: Settings | None = None,
        offline: Settings | None = None,
    ) -> None:
        super().__init__(pet, name, icon, demo=demo)
        self.setWindowTitle("PixelPet AI · Результат анализа")
        self._plain = as_text(result, demo=demo)
        self.reader = _reader()
        self.reader.setFocus()
        self.reader.setHtml(_report_html(result))
        self.reader.document().setTextWidth(self.width() - 75)
        height = int(self.reader.document().size().height()) + 194
        self.setFixedHeight(min(max(height, 260), 556, self.area.height()))
        self.content.addWidget(self.reader, 1)
        self._report_height = self.height()
        self.questions: QuestionPage | None = None
        self._report_actions = QWidget()
        row = QHBoxLayout(self._report_actions)
        row.setContentsMargins(0, 0, 0, 0)
        self.copy = _button("Копировать результат", "" if recipient else "primary")
        self.copy.clicked.connect(self._copy)
        row.addWidget(self.copy)
        self.content.addWidget(self._report_actions)
        if recipient is not None and not demo:
            self.ask = _button("Задать вопрос", "primary")
            self.ask.clicked.connect(self._toggle_page)
            row.addWidget(self.ask)
            self.questions = QuestionPage(recipient, offline=offline)
            self.questions.back.clicked.connect(self._toggle_page)
            self.questions.hide()
            self.content.addWidget(self.questions, 1)
        self._restore = QTimer(self, singleShot=True)
        self._restore.timeout.connect(self._reset_button)

    @Slot()
    def _toggle_page(self) -> None:
        if self.questions is None:
            return
        asking = self.questions.isHidden()
        self.reader.setVisible(not asking)
        self._report_actions.setVisible(not asking)
        self.questions.setVisible(asking)
        self.setFixedHeight(min(556, self.area.height()) if asking else self._report_height)
        beside(self, self._pet)
        if asking:
            self.questions.entry.setFocus()
        else:
            self.reader.setFocus()

    @Slot()
    def _copy(self) -> None:
        QApplication.clipboard().setText(self._plain)
        self.copy.setText("Скопировано")
        self._restore.start(1600)

    @Slot()
    def _reset_button(self) -> None:
        self.copy.setText("Копировать результат")
