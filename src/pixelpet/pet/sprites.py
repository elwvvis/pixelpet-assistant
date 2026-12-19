from pathlib import Path

from PySide6.QtCore import QSize
from PySide6.QtGui import QPixmap

from pixelpet.errors import PetError
from pixelpet.pet import State

FRAME_MS = 125
FRAME_SIZE = 48
SCALE = 3


def asset_root() -> Path:
    package = Path(__file__).resolve().parents[1]
    bundled = package / "assets"
    return bundled if bundled.is_dir() else package.parents[1] / "assets"


def load_frames(directory: Path) -> dict[State, list[QPixmap]]:
    clips: dict[State, list[QPixmap]] = {}
    for state in State:
        paths = sorted((directory / state.value).glob("*.png"))
        if not paths:
            raise PetError(f"В папке assets/{state.value} нет PNG-кадров.")
        frames = []
        for path in paths:
            frame = QPixmap(str(path))
            if frame.size() != QSize(FRAME_SIZE, FRAME_SIZE) or not frame.hasAlphaChannel():
                raise PetError(f"Проверьте {state.value}/{path.name}. Нужен прозрачный PNG 48×48.")
            frames.append(frame)
        clips[state] = frames
    return clips
