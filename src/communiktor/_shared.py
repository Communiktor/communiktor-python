from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx

from .errors import CommuniktorError

VERSION = "1.0.0"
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
    return {"Accept": "application/json", "X-API-KEY": api_key, "User-Agent": f"communiktor-python/{VERSION}"}


def read(response: httpx.Response) -> Any:
    """The ``data`` of an answer."""
    try:
        answer = json.loads(response.content)
    except ValueError:
        answer = None  # Not from the API: a proxy on the way.
    if not isinstance(answer, dict):
        answer = {}
    if response.status_code >= 400 or answer.get("success") is not True:
        raise CommuniktorError(
            answer.get("message") or f"Communiktor answered {response.status_code}.", response.status_code
        )
    return answer.get("data")


def upload_timeout(timeout: float, content: bytes) -> float:
    """A slow line has time: one more second for each 50 KB."""
    return timeout + len(content) / 50_000


def not_sent(status: int = 0) -> CommuniktorError:
    said = f" ({status})" if status else ""
    return CommuniktorError(
        f"The file could not be sent{said}. No message left: you can try again.", status, uncertain=False
    )


def no_answer(error: httpx.TransportError) -> CommuniktorError:
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return CommuniktorError(f"Communiktor could not be reached: {error}")
    return CommuniktorError(
        "No answer from Communiktor. The request may have been taken: check before you send it again.", uncertain=True
    )
