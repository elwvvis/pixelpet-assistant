from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from dotenv import dotenv_values

from pixelpet.errors import PetError


@dataclass(frozen=True, slots=True)
class Settings:
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    model: str = ""

    @property
    def is_ollama(self) -> bool:
        try:
            url = httpx.URL(self.base_url)
            return (
                url.scheme == "http"
                and url.host in {"localhost", "127.0.0.1", "::1"}
                and url.path.rstrip("/") == "/api"
            )
        except (httpx.InvalidURL, ValueError):
            return False

    def validate(self) -> None:
        if not self.api_key and not self.is_ollama:
            raise PetError("Укажите LLM_API_KEY в .env или запустите деморежим.")
        if self.api_key and (not self.api_key.isascii() or not self.api_key.isprintable()):
            raise PetError("Проверьте значение LLM_API_KEY в .env.")
        if not self.model.strip() or not self.model.isprintable():
            raise PetError("Укажите название модели в LLM_MODEL.")
        if self.is_ollama and "cloud" in self.model.lower():
            raise PetError("Для локального разбора выберите скачанную модель без метки cloud.")
        try:
            url = httpx.URL(self.base_url)
            host = url.host
        except (httpx.InvalidURL, ValueError):
            raise PetError("Проверьте адрес LLM_BASE_URL.") from None
        local = host in {"localhost", "127.0.0.1", "::1"}
        if (
            not host
            or not self.base_url.isascii()
            or not self.base_url.isprintable()
            or any(char in self.base_url for char in " @?#\\")
            or (url.port is not None and not 1 <= url.port <= 65535)
            or not (url.scheme == "https" or (local and url.scheme == "http"))
        ):
            raise PetError("Проверьте LLM_BASE_URL. Для внешнего API нужен адрес HTTPS.")


def load_settings() -> Settings:
    try:
        values = dotenv_values(Path(".env"), encoding="utf-8-sig", interpolate=False)
    except (OSError, UnicodeError):
        values = {}

    def read(name: str) -> str:
        return os.environ.get(name, values.get(name) or "").strip()

    return Settings(
        api_key=read("LLM_API_KEY"),
        base_url=read("LLM_BASE_URL").rstrip("/"),
        model=read("LLM_MODEL"),
    )
