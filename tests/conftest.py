import os
from collections.abc import Callable
from time import monotonic, sleep

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication(["pixelpet-tests"])


@pytest.fixture
def wait_until(app: QApplication) -> Callable[[Callable[[], bool]], None]:

    def wait(condition: Callable[[], bool]) -> None:
        deadline = monotonic() + 5.0
        while not condition():
            if monotonic() > deadline:
                pytest.fail("Qt did not reach the expected state in 5 seconds")
            app.processEvents()
            sleep(0.01)

    return wait
