from collections.abc import Iterator

import httpx

from pixelpet.errors import PetError

_RESPONSE_LIMIT = 256 * 1024


def bounded_chunks(response: httpx.Response) -> Iterator[bytes]:
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > _RESPONSE_LIMIT:
            raise PetError("Модель вернула слишком большой ответ.")
        yield chunk


def response_lines(response: httpx.Response) -> Iterator[bytes]:
    pending = bytearray()
    for chunk in bounded_chunks(response):
        pending.extend(chunk)
        while (end := pending.find(b"\n")) != -1:
            line = bytes(pending[:end]).strip()
            del pending[: end + 1]
            if line:
                yield line
    if pending.strip():
        yield bytes(pending)
