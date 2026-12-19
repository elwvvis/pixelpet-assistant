from threading import Event, Thread

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from pixelpet.errors import PetError
from pixelpet.llm.gigachat import check_key
from pixelpet.services.secrets import delete_key, save_key
from pixelpet.ui.panels import _button, _label
from pixelpet.ui.style import STYLE


class KeyDialog(QDialog):
    _checked = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, connected: bool = False) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("PixelPet AI · GigaChat")
        self.setMinimumWidth(464)
        self.setStyleSheet(
            STYLE
            + """
            QDialog { background: #fff9ef; }
            QLineEdit { font: 16px 'Segoe UI'; color: #442d27; background: white;
                border: 1px solid #bd8964; border-radius: 9px; padding: 10px; }
            QLineEdit:focus { border: 2px solid #a34b23; padding: 9px; }
            QLabel#status { color: #8c3d31; font-size: 14px; }
            """
        )
        self._closed = Event()
        self._checked.connect(self._finish_check)
        self.finished.connect(self._clear)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 22)
        layout.setSpacing(12)
        layout.addWidget(_label("GigaChat Pro", "question"))
        layout.addWidget(
            self._paragraph(
                "Вставьте Authorization Key из раздела «Настройки API» в Сбер Studio. "
                "Client ID и Client Secret по отдельности не подойдут."
            )
        )
        self.entry = QLineEdit()
        self.entry.setAccessibleName("Authorization Key")
        self.entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.entry.setPlaceholderText("Вставьте ключ сюда")
        self.entry.setClearButtonEnabled(True)
        layout.addWidget(self.entry)
        layout.addWidget(
            self._paragraph(
                "Для проверки ключ получит только Сбер. Windows сохранит его "
                "в зашифрованном виде для вашей учётной записи. Кот спросит разрешение "
                "перед отправкой каждого документа."
            )
        )
        self.status = self._paragraph("Ключ уже сохранён. Здесь его можно заменить или удалить.")
        self.status.setObjectName("status")
        self.status.setVisible(connected)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.remove = _button("Удалить ключ")
        self.remove.setVisible(connected)
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.remove)
        row.addStretch()
        cancel = _button("Отмена")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.submit = _button("Проверить и сохранить", "primary")
        self.submit.setDefault(True)
        self.submit.clicked.connect(self._verify)
        row.addWidget(self.submit)
        layout.addLayout(row)
        self.entry.setFocus()

    @staticmethod
    def _paragraph(text: str) -> QLabel:
        label = _label(text)
        label.setWordWrap(True)
        label.setMinimumWidth(410)
        return label

    @Slot(int)
    def _clear(self, result: int) -> None:
        self._closed.set()
        self.entry.clear()

    def _show_status(self, message: str) -> None:
        self.status.setText(message)
        self.status.show()
        self.adjustSize()

    @Slot()
    def _verify(self) -> None:
        if not self.submit.isEnabled():
            return
        key = self.entry.text().strip()
        if not key:
            self._show_status("Вставьте Authorization Key.")
            return
        self.entry.setReadOnly(True)
        self.submit.setEnabled(False)
        self.remove.setEnabled(False)
        self._show_status("Проверяю ключ в Сбере…")

        def worker() -> None:
            error = ""
            try:
                check_key(key)
            except PetError as exc:
                error = str(exc)
            except Exception:
                error = "Не удалось проверить ключ. Попробуйте ещё раз."
            if not self._closed.is_set():
                self._checked.emit(error)

        Thread(target=worker, daemon=True).start()

    @Slot(str)
    def _finish_check(self, error: str) -> None:
        if self._closed.is_set():
            return
        if not error:
            try:
                save_key(self.entry.text().strip())
            except PetError as exc:
                error = str(exc)
            else:
                self.accept()
                return
        self.entry.setReadOnly(False)
        self.submit.setEnabled(True)
        self.remove.setEnabled(True)
        self._show_status(error)
        self.entry.setFocus()
        self.entry.selectAll()

    @Slot()
    def _remove(self) -> None:
        choice = QMessageBox.question(
            self,
            "PixelPet AI",
            "Удалить ключ с этого компьютера и вернуться к настройкам из .env? "
            "Ключ в Сбер Studio останется действующим.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice == QMessageBox.StandardButton.Yes:
            try:
                delete_key()
            except PetError as exc:
                self._show_status(str(exc))
            else:
                self.accept()
