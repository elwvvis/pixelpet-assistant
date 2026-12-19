from collections.abc import Callable, Iterable, Iterator
from io import BytesIO
from pathlib import Path
from stat import S_ISREG

from pixelpet.errors import PetError

from ._readers import read_docx, read_pdf, read_plain, read_pptx

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
_READERS: dict[str, Callable[[BytesIO], Iterator[str]]] = {
    ".pdf": read_pdf,
    ".docx": read_docx,
    ".pptx": read_pptx,
    ".txt": read_plain,
    ".md": read_plain,
}


def _check_size(size: int) -> None:
    if not size:
        raise PetError("Файл пуст. Выберите документ с текстом.")
    if size > MAX_FILE_BYTES:
        limit = MAX_FILE_BYTES // (1024 * 1024)
        raise PetError(f"Файл больше {limit} МиБ. Выберите документ поменьше.")


def validate_file(path: Path) -> None:
    if path.suffix.lower() not in _READERS:
        raise PetError("Поддерживаются только PDF, DOCX, PPTX, TXT и MD.")
    try:
        info = path.stat()
    except OSError as exc:
        raise PetError("Файл недоступен. Проверьте путь и права доступа.") from exc
    if not S_ISREG(info.st_mode):
        raise PetError("Выберите отдельный файл с документом.")
    _check_size(info.st_size)


def _collect_text(parts: Iterable[str], suffix: str) -> str:
    chunks: list[str] = []
    length = 0
    for part in parts:
        if not part:
            continue
        length += len(part) + (1 if chunks else 0)
        if length > MAX_TEXT_CHARS:
            limit = f"{MAX_TEXT_CHARS:,}".replace(",", " ")
            raise PetError(f"Больше {limit} символов. Разделите документ на части.")
        chunks.append(part)
    text = "\n".join(chunks).strip()
    if text:
        return text
    if suffix == ".pdf":
        raise PetError("В PDF нет текстового слоя. Сначала распознайте текст.")
    raise PetError("В документе нет текста для анализа.")


def extract_text(path: Path) -> str:
    validate_file(path)
    try:
        with path.open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise PetError("Не удалось открыть файл. Проверьте права доступа.") from exc
    _check_size(len(data))
    suffix = path.suffix.lower()
    try:
        return _collect_text(_READERS[suffix](BytesIO(data)), suffix)
    except PetError:
        raise
    except Exception as exc:
        raise PetError("Не удалось прочитать документ. Проверьте формат и целостность.") from exc
