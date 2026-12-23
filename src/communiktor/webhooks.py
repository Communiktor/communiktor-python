from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import cast

from .errors import SignatureError
from .types import Event


def verify_webhook(body: bytes | str, signature: str | None, secret: str, *, tolerance: float = 300) -> Event:
    """Checks that an event comes from Communiktor, and reads it.

    Give the body as it was received, before any JSON parsing, the
    ``X-Communiktor-Signature`` header, and the secret of the address (whsec_...).
    Raises a ``SignatureError`` otherwise: answer 401.
    """
    raw = body.encode() if isinstance(body, str) else body
    if not secret:
        raise SignatureError("The secret of the webhook is missing.")
    parts = re.fullmatch(r"t=([0-9]{1,15}),v1=([0-9a-f]{64})", signature or "")
    if not parts:
        raise SignatureError("The signature is missing or cannot be read.")
    if abs(time.time() - int(parts[1])) > tolerance:
        raise SignatureError("The event is too old.")
    expected = hmac.new(secret.encode(), parts[1].encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, parts[2]):
        raise SignatureError("The signature does not match.")
    return cast(Event, json.loads(raw))
