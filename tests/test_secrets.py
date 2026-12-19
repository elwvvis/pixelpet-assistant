import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from pixelpet.errors import PetError
from pixelpet.services.secrets import delete_key, load_key, save_key

windows = pytest.mark.skipif(sys.platform != "win32", reason="Требуется Windows DPAPI")


@pytest.fixture(autouse=True)
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path / "PixelPetAI" / "gigachat.bin"


def test_missing_key(key_file: Path) -> None:
    assert load_key() == ""
    delete_key()
    assert not key_file.parent.exists()


@windows
def test_key_roundtrip(key_file: Path) -> None:
    value = "synthetic-ключ-для-проверки"
    save_key(value)
    assert value.encode() not in key_file.read_bytes()
    assert load_key() == value
    save_key("synthetic-second")
    assert load_key() == "synthetic-second"
    assert list(key_file.parent.iterdir()) == [key_file]
    delete_key()
    assert not key_file.exists()
    assert load_key() == ""


@windows
def test_broken_key(key_file: Path) -> None:
    key_file.parent.mkdir()
    key_file.write_bytes(b"synthetic-damaged")
    with pytest.raises(PetError) as error:
        load_key()
    assert "synthetic-damaged" not in str(error.value)


@windows
def test_failed_replace(key_file: Path) -> None:
    save_key("synthetic-first")
    with (
        patch("os.replace", side_effect=PermissionError("synthetic-second")),
        pytest.raises(PetError) as error,
    ):
        save_key("synthetic-second")
    assert "synthetic-second" not in str(error.value)
    assert load_key() == "synthetic-first"
    assert list(key_file.parent.iterdir()) == [key_file]


def test_no_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOCALAPPDATA")
    with pytest.raises(PetError):
        save_key("synthetic-only")
