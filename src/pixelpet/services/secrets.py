import ctypes
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from pixelpet.errors import PetError

_CRYPTPROTECT_UI_FORBIDDEN = 1
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x800


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _key_path() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", ""))
    if sys.platform != "win32" or not root.is_absolute():
        raise PetError("Недоступно локальное хранилище ключей Windows.")
    return root / "PixelPetAI" / "gigachat.bin"


def _crypt(data: bytes, *, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise PetError("Хранилище ключей доступно только в Windows.")

    api = ctypes.WinDLL("crypt32.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32)
    transform = api.CryptProtectData if protect else api.CryptUnprotectData
    pointer = ctypes.c_void_p
    blob = ctypes.POINTER(_Blob)
    transform.argtypes = [blob, pointer, blob, pointer, pointer, ctypes.c_uint32, blob]
    transform.restype = ctypes.c_int
    free = ctypes.WinDLL("kernel32.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32).LocalFree
    free.argtypes = [pointer]
    free.restype = pointer

    buffer = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buffer))
    result = _Blob()
    try:
        ok = transform(
            ctypes.byref(source),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(result),
        )
        if not ok or not result.data:
            raise OSError("DPAPI")
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(buffer, 0, len(data))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            free(result.data)


def load_key() -> str:
    if sys.platform != "win32":
        return ""
    try:
        encrypted = _key_path().read_bytes()
    except FileNotFoundError:
        return ""
    except OSError:
        raise PetError("Не удалось открыть хранилище ключа GigaChat.") from None
    try:
        return _crypt(encrypted, protect=False).decode("utf-8")
    except (OSError, UnicodeError):
        raise PetError("Не удалось прочитать ключ GigaChat. Сохраните его заново.") from None


def save_key(key: str) -> None:
    if not key.strip():
        raise PetError("Введите ключ GigaChat.")
    path = _key_path()
    try:
        encrypted = _crypt(key.encode("utf-8"), protect=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as file:
                temporary = Path(file.name)
                file.write(encrypted)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        except OSError:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise
    except (OSError, UnicodeError):
        raise PetError("Не удалось сохранить ключ GigaChat в Windows.") from None


def delete_key() -> None:
    if sys.platform != "win32":
        return
    try:
        _key_path().unlink(missing_ok=True)
    except OSError:
        raise PetError("Не удалось удалить сохранённый ключ GigaChat.") from None
