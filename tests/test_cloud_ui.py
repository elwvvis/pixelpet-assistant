import json
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx
import pytest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton

from pixelpet.config import Settings
from pixelpet.errors import PetError
from pixelpet.llm import gigachat
from pixelpet.models import Analysis
from pixelpet.pet import State
from pixelpet.ui.gigachat import KeyDialog
from pixelpet.ui.panels import ConsentPanel, ResultPanel
from pixelpet.ui.session import Session

Wait = Callable[[Callable[[], bool]], None]
_LOCAL = Settings("", "http://127.0.0.1:11435/api", "qwen3:1.7b")
_REPORT = Analysis(title="Проект", summary="Содержание тестового документа.")


def test_save_only_after_verification(app: QApplication, wait_until: Wait) -> None:
    dialog = KeyDialog()
    dialog.show()
    assert dialog.entry.echoMode() == QLineEdit.EchoMode.Password
    with (
        patch(
            "pixelpet.ui.gigachat.check_key", side_effect=[PetError("Ошибка проверки"), None]
        ) as check,
        patch("pixelpet.ui.gigachat.save_key") as save,
    ):
        dialog.entry.setText("bad")
        dialog.submit.click()
        wait_until(dialog.submit.isEnabled)
        assert dialog.status.text() == "Ошибка проверки"
        save.assert_not_called()
        dialog.entry.setText(" test-only ")
        dialog.submit.click()
        wait_until(lambda: dialog.result() == QDialog.DialogCode.Accepted)
        assert dialog.entry.text() == ""
        check.assert_called_with("test-only")
        save.assert_called_once_with("test-only")
    dialog.deleteLater()


def test_cancel_verification(app: QApplication, wait_until: Wait) -> None:
    dialog = KeyDialog(connected=True)
    dialog.show()
    started, release, done = Event(), Event(), Event()

    def check(key: str) -> None:
        started.set()
        release.wait(5)
        done.set()

    with (
        patch("pixelpet.ui.gigachat.check_key", side_effect=check),
        patch("pixelpet.ui.gigachat.save_key") as save,
    ):
        dialog.entry.setText("test-only")
        dialog.submit.click()
        try:
            wait_until(started.is_set)
            assert not dialog.submit.isEnabled()
            dialog.reject()
        finally:
            release.set()
        wait_until(done.is_set)
        app.processEvents()
        save.assert_not_called()
        assert dialog.entry.text() == ""
    dialog.deleteLater()


@pytest.mark.parametrize("action", ["Отмена", "На компьютере", "Отправить"])
def test_choice_for_one_document(
    app: QApplication, wait_until: Wait, tmp_path: Path, action: str
) -> None:
    session = Session(_LOCAL, demo=False)
    session.use_key("test-only")
    session.pet.show()
    path = tmp_path / "Проект.txt"
    source = "Сведения о проекте."
    path.write_text(source, encoding="utf-8")
    response = httpx.Response(
        200, json={"done": True, "message": {"content": _REPORT.model_dump_json()}}
    )
    with (
        patch.object(gigachat, "analyze_document", return_value=_REPORT) as cloud,
        patch.object(httpx, "stream", return_value=nullcontext(response)) as local,
        patch.object(httpx, "Client") as client,
    ):
        session.feeding.feed([path])
        wait_until(lambda: isinstance(session.panel, ConsentPanel))
        panel = session.panel
        assert isinstance(panel, ConsentPanel)
        assert not cloud.called and not local.called and not client.called
        button = next(b for b in panel.findChildren(QPushButton) if b.text() == action)
        button.click()
        wait_until(lambda: not session.feeding.busy)
        if action == "Отмена":
            assert session.feeding.state is State.IDLE
            assert not cloud.called and not local.called
        else:
            assert isinstance(session.panel, ResultPanel)
            assert session.panel.isVisible()
            assert _REPORT.summary in session.panel.reader.toPlainText()
            if action == "На компьютере":
                cloud.assert_not_called()
                local.assert_called_once()
                assert local.call_args.args[1] == f"{_LOCAL.base_url}/chat"
                assert "test-only" not in repr(local.call_args)
            else:
                local.assert_not_called()
                cloud.assert_called_once()
                document, settings, system = cloud.call_args.args
                assert json.loads(document) == {"document": source}
                assert settings.base_url == gigachat.BASE_URL
                assert "подробный" in system
            session.panel.close()
        client.assert_not_called()
        assert session.feeding.settings.base_url == gigachat.BASE_URL
    assert path.read_text(encoding="utf-8") == source
    session.pet.close()
    session.pet.deleteLater()
