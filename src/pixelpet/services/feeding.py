from collections.abc import Callable, Sequence
from pathlib import Path
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal, SignalInstance, Slot

from pixelpet.config import Settings
from pixelpet.errors import GigaConnectionError, PetError
from pixelpet.llm import analyze, ask_document, demo_analysis, gigachat
from pixelpet.models import Analysis
from pixelpet.parsers import extract_text, validate_file
from pixelpet.pet import State


class Feeding(QObject):
    state_changed = Signal(object)
    notice = Signal(str)
    consent_requested = Signal(str, int)
    completed = Signal(str, object)
    answered = Signal(str, str)
    _reply = Signal(object, str, str)
    _checked = Signal(object)
    _parsed = Signal(object)
    _analyzed = Signal(object)
    _received = Signal(int)
    _connection_failed = Signal(str)
    _failed = Signal(str)

    def __init__(self, settings: Settings, *, demo: bool) -> None:
        super().__init__()
        self.settings = settings
        self.demo = demo
        self.state = State.IDLE
        self.busy = False
        self._name = ""
        self._text = ""
        self._awaiting_consent = False
        self.retry_reason = ""
        self._source: tuple[str, Settings] | None = None
        self._pending: object | None = None
        self._stopping = Event()
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown)
        self._reset = QTimer(self, singleShot=True)
        self._reset.timeout.connect(self._idle)
        self._clock = QTimer(self, interval=1000)
        self._clock.timeout.connect(self._show_progress)
        self._started = 0.0
        self._characters = 0
        self._received.connect(self._record_size)
        self._checked.connect(self._eat)
        self._parsed.connect(self._got_text)
        self._analyzed.connect(self._success)
        self._connection_failed.connect(self._offer_retry)
        self._failed.connect(self._error)
        self._reply.connect(self._show_reply)

    def _run(self, action: Callable[[], object], done: SignalInstance) -> None:

        def work() -> None:
            signal = done
            try:
                result = action()
            except GigaConnectionError as exc:
                signal, result = self._connection_failed, str(exc)
            except PetError as exc:
                signal, result = self._failed, str(exc)
            except Exception:
                signal = self._failed
                result = "Не удалось обработать документ. Попробуйте другой файл."
            if not self._stopping.is_set():
                signal.emit(result)

        Thread(target=work, daemon=True).start()

    @Slot()
    def _shutdown(self) -> None:
        self._stopping.set()
        self._source = None
        self._pending = None
        self._clock.stop()
        self._awaiting_consent = False
        self.retry_reason = ""
        self._text = ""

    def _set_state(self, state: State) -> None:
        self.state = state
        self.state_changed.emit(state)

    @Slot()
    def _idle(self) -> None:
        self._set_state(State.IDLE)

    @Slot(object)
    def feed(self, paths: Sequence[Path]) -> None:
        if self.busy:
            self.notice.emit("Я ещё занят. Дождитесь результата первого разбора.")
            return
        self._reset.stop()
        self.forget_report()
        if self.state is not State.IDLE:
            self._idle()
        if len(paths) != 1:
            self._error("Перетащите один файл из Проводника.")
            return
        self.busy = True
        path = paths[0]
        self._name = path.name

        def check() -> Path:
            validate_file(path)
            return path

        self._run(check, self._checked)

    @Slot(object)
    def _eat(self, path: Path) -> None:
        self._set_state(State.EATING)
        self._run(lambda: extract_text(path), self._parsed)

    @Slot(object)
    def animation_finished(self, state: State) -> None:
        if state != self.state:
            return
        if state is State.EATING:
            self._set_state(State.THINKING)
            if self._text:
                self._prepare_analysis()
        elif state is State.HAPPY:
            self._idle()

    @Slot(object)
    def _got_text(self, text: str) -> None:
        self._text = text
        if self.state is State.THINKING:
            self._prepare_analysis()

    def _prepare_analysis(self) -> None:
        if self.demo:
            QTimer.singleShot(1400, self._demo)
            return
        try:
            self.settings.validate()
        except PetError as exc:
            self._error(str(exc))
            return
        self._awaiting_consent = True
        self.consent_requested.emit(self._name, len(self._text))

    @Slot()
    def _demo(self) -> None:
        self._run(lambda: demo_analysis(self._text), self._analyzed)

    @Slot(str)
    def _offer_retry(self, message: str) -> None:
        if self._source is None or self._source[1].base_url.rstrip("/") != gigachat.BASE_URL:
            self._error(message)
            return
        self._clock.stop()
        self._text, self._source = self._source[0], None
        self.retry_reason = message or "GigaChat не ответил."
        self._set_state(State.ERROR)
        self._prepare_analysis()

    @Slot(bool)
    def confirm(self, allowed: bool, *, offline: Settings | None = None) -> None:
        if not self._awaiting_consent:
            return
        self._awaiting_consent = False
        text, self._text = self._text, ""
        retry = bool(self.retry_reason)
        self.retry_reason = ""
        if allowed:
            if offline is not None and not offline.is_ollama:
                self._error("Для разбора на компьютере требуется локальная модель.")
                return
            settings = offline or self.settings
            self._source = text, settings
            if retry:
                self._set_state(State.THINKING)
            self._started = monotonic()
            self._characters = 0
            self._clock.start()
            self._show_progress()
            self._run(lambda: analyze(text, settings, progress=self._progress), self._analyzed)
        else:
            self.busy = False
            self._idle()
            if retry:
                self.notice.emit("Повторный запрос отменён.")
            else:
                self.notice.emit("Отправка отменена. Текст остался на компьютере.")

    def _progress(self, count: int) -> None:
        if not self._stopping.is_set():
            self._received.emit(count)

    @Slot(int)
    def _record_size(self, count: int) -> None:
        self._characters = count

    @Slot()
    def _show_progress(self) -> None:
        seconds = int(monotonic() - self._started)
        if self._characters:
            message = f"Пишу разбор · {seconds} с\nПолучено {self._characters} симв."
        else:
            message = f"Жду ответа модели · {seconds} с"
        self.notice.emit(message)

    @Slot(object)
    def _success(self, result: Analysis) -> None:
        self._clock.stop()
        self.busy = False
        self._text = ""
        self._set_state(State.HAPPY)
        self.completed.emit(self._name, result)

    @Slot(str)
    def _error(self, message: str) -> None:
        self._clock.stop()
        self.busy = False
        self.retry_reason = ""
        self._source = None
        self._text = ""
        self._set_state(State.ERROR)
        self.notice.emit(message)
        self._reset.start(6000)

    @property
    def recipient(self) -> Settings | None:
        return self._source[1] if self._source else None

    @Slot()
    def forget_report(self) -> None:
        self._source = None
        if self._pending is not None:
            self._pending = None
            self.busy = False
            self._idle()

    @Slot(str)
    def ask(self, question: str, *, offline: Settings | None = None) -> None:
        if self.busy or self._source is None:
            self.answered.emit("", "Этот разбор уже закрыт или кот занят.")
            return
        text, settings = self._source
        if offline is not None:
            if not offline.is_ollama or settings.base_url.rstrip("/") != gigachat.BASE_URL:
                self.answered.emit("", "Локальный ответ недоступен.")
                return
            settings = offline
        ticket = object()
        self._pending = ticket
        self.busy = True
        self._set_state(State.THINKING)

        def work() -> None:
            answer = error = ""
            try:
                answer = ask_document(text, question, settings)
            except PetError as exc:
                error = str(exc)
            except Exception:
                error = "Не удалось получить ответ. Попробуйте снова."
            if not self._stopping.is_set():
                self._reply.emit(ticket, answer, error)

        Thread(target=work, daemon=True).start()

    @Slot(object, str, str)
    def _show_reply(self, ticket: object, answer: str, error: str) -> None:
        if ticket is not self._pending:
            return
        self._pending = None
        self.busy = False
        self._set_state(State.IDLE if error else State.HAPPY)
        self.answered.emit(answer, error)
