import hashlib
import hmac
import math
import time

import pytest

from communiktor import SignatureError, verify_webhook

SECRET = "whsec_test"
BODY = '{"event":"message.incoming","instance":"SHOP","data":{"message":{"text":"Ça va ? 👋"},"metadata":{}}}'


def sign(body: str, at: float | None = None, secret: str = SECRET) -> str:
    seconds = int(time.time() if at is None else at)
    return f"t={seconds},v1={hmac.new(secret.encode(), f'{seconds}.{body}'.encode(), hashlib.sha256).hexdigest()}"


def test_reads_an_event_that_comes_from_communiktor() -> None:
    for body in (BODY, BODY.encode()):
        assert verify_webhook(body, sign(BODY), SECRET)["data"]["message"]["text"] == "Ça va ? 👋"


@pytest.mark.parametrize(
    ("body", "signature", "secret"),
    [
        (BODY.replace("SHOP", "EVIL"), sign(BODY), SECRET),
        (BODY, sign(BODY, secret="whsec_other"), SECRET),
        (BODY, sign(BODY, time.time() - 400), SECRET),
        *((BODY, f"t={'9' * digits},v1={'0' * 64}", SECRET) for digits in (16, 400, 5000)),
        (BODY, None, SECRET),
        (BODY, sign(BODY) + "\n", SECRET),
        (BODY, sign(BODY, secret=""), ""),
    ],
    ids=[
        "changed",
        "another secret",
        "too old",
        *("16 digits", "400 digits", "5000 digits"),
        "not signed",
        "badly written",
        "no secret set",
    ],
)
def test_refuses_any_other(body: str, signature: str | None, secret: str) -> None:
    with pytest.raises(SignatureError):
        verify_webhook(body, signature, secret)


def test_the_same_signature_as_the_other_libraries() -> None:
    """Shared by all our libraries: a change here would break them."""
    signature = "t=1793181600,v1=e8c3f758bd2f87426cec60a62b1763754869168a30ab0d940dc79b8a4e6d5694"
    body = '{"event":"instance.connected","instance":"SHOP","data":null}'
    assert verify_webhook(body, signature, "whsec_shared", tolerance=math.inf)["event"] == "instance.connected"
