import sys
from functools import partial

from PySide6.QtCore import QObject, Slot
from PySide6.QtWidgets import QDialog

from pixelpet.config import Settings
from pixelpet.errors import PetError
from pixelpet.llm import gigachat
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.pet.sprites import asset_root, load_frames
from pixelpet.services.feeding import Feeding
from pixelpet.services.secrets import load_key
from pixelpet.ui.desktop import DesktopPet
from pixelpet.ui.geometry import beside
from pixelpet.ui.gigachat import KeyDialog
from pixelpet.ui.panels import ConsentPanel, Notice, Panel, ResultPanel


class Session(QObject):
    def __init__(self, settings: Settings, *, demo: bool) -> None:
        super().__init__()
        self.clips = load_frames(asset_root())
        self.pet = DesktopPet(self.clips, allow_setup=not demo and sys.platform == "win32")
        self._default = settings
        self.local = settings if settings.is_ollama else None
        self.feeding = Feeding(settings, demo=demo)
        self.notice = Notice(self.pet)
        self.panel: Panel | None = None

        self.pet.dropped.connect(self.feeding.feed)
        self.pet.configure.connect(self._configure)
        self.pet.moved.connect(self._follow)
        self.pet.animation_finished.connect(self.feeding.animation_finished)
        self.feeding.state_changed.connect(self._play)
        self.feeding.notice.connect(self._notify)
        self.feeding.consent_requested.connect(self._ask)
        self.feeding.completed.connect(self._result)

    def use_key(self, key: str) -> None:
        if isinstance(self.panel, ResultPanel):
            self.panel.close()
        self.feeding.settings = (
            Settings(key, gigachat.BASE_URL, gigachat.MODEL) if key else self._default
        )

    @Slot()
    def _configure(self) -> None:
        if self.feeding.busy:
            self.notice.display("Дождитесь завершения разбора или закройте подтверждение.")
            return
        connected = self.feeding.settings.base_url == gigachat.BASE_URL
        dialog = KeyDialog(self.pet, connected=connected)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                key = load_key()
            except PetError as exc:
                self.notice.display(str(exc), persistent=True)
            else:
                self.use_key(key)
                self.notice.display("GigaChat Pro подключён." if key else "Ключ удалён.")
        dialog.deleteLater()

    @Slot(object)
    def _play(self, state: State) -> None:
        if state in (State.EATING, State.ERROR) and self.panel is not None:
            self.panel.close()
        if state is not State.IDLE:
            self.notice.hide()
        self.pet.play(state)

    @Slot(str)
    def _notify(self, message: str) -> None:
        self.notice.display(message, persistent=self.feeding.state is State.ERROR)

    @Slot()
    def _follow(self) -> None:
        if self.notice.isVisible():
            beside(self.notice, self.pet, above=True)
        if self.panel is not None:
            beside(self.panel, self.pet)

    @Slot(str, int)
    def _ask(self, name: str, count: int) -> None:
        reason = self.feeding.retry_reason
        self.panel = ConsentPanel(
            self.pet,
            name,
            self.clips[State.ERROR if reason else State.IDLE][0],
            count,
            self.feeding.settings,
            offline=self.local if self.feeding.settings.base_url == gigachat.BASE_URL else None,
            retry_reason=reason,
        )
        self.panel.finished.connect(self._decision)
        self.panel.present()

    @Slot(int)
    def _decision(self, result: int) -> None:
        local = isinstance(self.panel, ConsentPanel) and self.panel.picked_local
        self.panel = None
        self.feeding.confirm(
            result == QDialog.DialogCode.Accepted, offline=self.local if local else None
        )

    @Slot(str, object)
    def _result(self, name: str, result: Analysis) -> None:
        recipient = self.feeding.recipient
        offline = self.local if recipient and recipient.base_url == gigachat.BASE_URL else None
        report = ResultPanel(
            self.pet,
            name,
            self.clips[State.HAPPY][0],
            result,
            demo=self.feeding.demo,
            recipient=recipient,
            offline=offline,
        )
        self.panel = report
        if report.questions is not None:
            report.questions.submitted.connect(self.feeding.ask)
            if offline is not None:
                report.questions.local_submitted.connect(partial(self.feeding.ask, offline=offline))
            self.feeding.answered.connect(report.questions.show_reply)
        report.finished.connect(self._closed)
        report.present()

    @Slot()
    def _closed(self) -> None:
        self.feeding.forget_report()
        self.panel = None
