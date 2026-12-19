import argparse
import sys

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from pixelpet.config import Settings, load_settings
from pixelpet.errors import PetError
from pixelpet.llm.portable import start_server
from pixelpet.services.secrets import load_key
from pixelpet.ui.gigachat import KeyDialog
from pixelpet.ui.session import Session


def main() -> int:
    parser = argparse.ArgumentParser(description="PixelPet AI — кот для анализа документов")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--demo", action="store_true", help="локальный пример без ключа и сети")
    modes.add_argument("--gigachat", action="store_true", help="подключить GigaChat в Windows")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("PixelPet AI")
    if args.gigachat:
        dialog = KeyDialog()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            QMessageBox.information(
                None,
                "PixelPet AI",
                "Ключ проверен и сохранён. Если кот открыт, выберите «Выход» в его меню. "
                "Запустите PixelPet AI с рабочего стола и перетащите документ на кота.",
            )
        return 0
    warning = ""
    try:
        key = "" if args.demo else load_key()
    except PetError as exc:
        key = ""
        warning = str(exc)
    try:
        settings = Settings() if args.demo else load_settings()
        session = Session(settings, demo=args.demo)
        if key:
            session.use_key(key)
    except PetError as exc:
        QMessageBox.critical(None, "PixelPet AI", str(exc))
        return 1
    try:
        server = start_server(settings)
    except PetError as exc:
        if not key:
            QMessageBox.critical(None, "PixelPet AI", str(exc))
            return 1
        server = None
        session.local = None
        warning = "Выбран GigaChat Pro. Локальный разбор недоступен."
    session.pet.show()
    if warning:
        session.notice.display(warning, persistent=True)
    elif args.demo:
        session.notice.display("Деморежим без сети. Перетащите на меня документ!")
    elif key:
        session.notice.display("GigaChat Pro · подробный разбор\nПеретащите документ на кота.")
    elif settings.is_ollama:
        session.notice.display(f"Локальный разбор · {settings.model}\nПеретащите документ на кота.")
    try:
        return app.exec()
    finally:
        if server is not None:
            server.kill()
            server.waitForFinished(3000)


if __name__ == "__main__":
    raise SystemExit(main())
