from __future__ import annotations

import json
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any

import httpx

from .errors import CommuniktorError

VERSION = "1.1.0"
Date = datetime | str


def clean(values: Mapping[str, Any]) -> dict[str, Any]:
    """The values given, with their dates written for the API."""
    return {
        name: _date(value) if isinstance(value, datetime) else value
        for name, value in values.items()
        if value is not None
    }


def _date(value: datetime) -> str:
    if value.tzinfo is None:
        raise CommuniktorError("This date has no time zone: datetime(2027, 1, 5, 9, tzinfo=ZoneInfo('Africa/Douala')).")
    return value.isoformat()


def headers(api_key: str) -> dict[str, str]:
    if not api_key:
        raise CommuniktorError("Give your API key: Communiktor(api_key).")
    if not (api_key.isascii() and api_key.isprintable()):
        # It goes in a header: what cannot be there would be shown in the error of httpx.
        raise CommuniktorError("This API key holds a line break or another character that no key has.")
    return {"Accept": "application/json", "X-API-KEY": api_key, "User-Agent": f"communiktor-python/{VERSION}"}


def key_header(idempotency_key: str | None) -> dict[str, str]:
    if idempotency_key is None:
        return {}
    if not (idempotency_key.isascii() and idempotency_key.isprintable() and 1 <= len(idempotency_key) <= 255):
        raise CommuniktorError(
            "An idempotency key has 1 to 255 characters, without accents: an order number or a UUID for example."
        )
    return {"Idempotency-Key": idempotency_key}


def read(response: httpx.Response) -> Any:
    """The ``data`` of an answer."""
    try:
        answer = json.loads(response.content)
    except ValueError:
        answer = None  # Not from the API: a proxy on the way.
    if not isinstance(answer, dict):
        answer = {}
    if not response.is_success or answer.get("success") is not True:
        raise CommuniktorError(
            answer.get("message") or f"Communiktor answered {response.status_code}.", response.status_code
        )
    return answer.get("data")


def upload_timeout(timeout: float, content: bytes) -> float:
    """A slow line has time: one more second for each 50 KB."""
    return timeout + len(content) / 50_000


_uploading = ContextVar("communiktor_uploading", default=False)


@contextmanager
def address_not_logged() -> Iterator[None]:
    """httpx logs the address of each request, and whoever has the one of an upload can send a file there."""
    token = _uploading.set(True)
    try:
        yield
    finally:
        _uploading.reset(token)


def _without_signature(record: logging.LogRecord) -> bool:
    if _uploading.get() and isinstance(record.args, tuple):
        record.args = tuple(arg.copy_with(query=None) if isinstance(arg, httpx.URL) else arg for arg in record.args)
    return True


logging.getLogger("httpx").addFilter(_without_signature)


def reason(error: httpx.TransportError) -> str:
    return str(error) or type(error).__name__


def not_sent(why: str, status: int = 0) -> CommuniktorError:
    return CommuniktorError(
        f"The file could not be sent ({why}). No message left: you can try again.", status, uncertain=False
    )


def no_answer(error: httpx.TransportError) -> CommuniktorError:
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return CommuniktorError(f"Communiktor could not be reached: {reason(error)}")
    return CommuniktorError(
        "No answer from Communiktor. The request may have been taken: check before you send it again. "
        f"({reason(error)})",
        uncertain=True,
    )
