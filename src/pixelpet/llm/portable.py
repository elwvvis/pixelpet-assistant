import os
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment

from pixelpet.config import Settings
from pixelpet.errors import PetError

_HOST = "127.0.0.1:11435"
PORTABLE_URL = f"http://{_HOST}/api"


def start_server(settings: Settings) -> QProcess | None:
    if settings.base_url != PORTABLE_URL:
        return None

    app_data = os.getenv("LOCALAPPDATA")
    if not app_data:
        raise PetError("Для этой установки Ollama требуется Windows.")
    root = Path(app_data) / "PixelPetAI"
    program = root / "ollama" / "ollama.exe"
    if not program.is_file():
        raise PetError("Локальная Ollama не установлена. Проверьте раздел Ollama в README.")

    environment = QProcessEnvironment.systemEnvironment()
    environment.insert("OLLAMA_HOST", _HOST)
    environment.insert("OLLAMA_MODELS", str(root / "models"))
    environment.insert("OLLAMA_NO_CLOUD", "1")
    environment.insert("OLLAMA_NUM_PARALLEL", "1")
    environment.insert("OLLAMA_MAX_LOADED_MODELS", "1")
    if settings.model == "qwen3:4b-instruct":
        environment.insert("OLLAMA_KV_CACHE_TYPE", "q8_0")
    environment.remove("LLM_API_KEY")

    server = QProcess()
    server.setProcessEnvironment(environment)
    server.setWorkingDirectory(str(program.parent))
    server.setStandardOutputFile(QProcess.nullDevice())
    server.setStandardErrorFile(QProcess.nullDevice())
    server.start(str(program), ["serve"])
    if not server.waitForStarted(3000) or server.waitForFinished(350):
        raise PetError("Ollama не запустилась. Проверьте, не открыт ли второй PixelPet.")
    return server
