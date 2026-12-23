import asyncio
import json
import logging
import traceback
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from communiktor import AsyncCommuniktor, Communiktor, CommuniktorError

Answer = tuple[int, Any] | Exception


class Api:
    """Keeps what it was asked and gives the answers prepared, in order."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        answer = self.answers.pop(0) if self.answers else (200, None)
        if isinstance(answer, Exception):
            raise answer
        status, data = answer
        if isinstance(data, str):
            return httpx.Response(status, text=data)
        return httpx.Response(status, json={"success": status < 400, "code": status, "message": "OK", "data": data})

    def client(self, instance: str | None = "SHOP") -> Communiktor:
        return Communiktor("key", instance, http_client=httpx.Client(transport=httpx.MockTransport(self)))

    def body(self, index: int = 0) -> Any:
        return json.loads(self.calls[index].content)


SENT = (200, {"message": "m-1"})


def refusal(status: int, message: str) -> Answer:
    return status, json.dumps({"success": False, "code": status, "message": message, "data": None})


def caught(call: Callable[[], object]) -> CommuniktorError:
    with pytest.raises(CommuniktorError) as info:
        call()
    return info.value


def test_sends_a_text_and_gives_its_identifier() -> None:
    api = Api(SENT)
    at = datetime(2027, 1, 5, 10, tzinfo=timezone(timedelta(hours=1)))
    assert api.client().messages.text("237690000000", "Ça va ?", sends_at=at, metadata={"order": 1024}) == "m-1"

    [call] = api.calls
    assert (call.method, call.url.path) == ("POST", "/messages/text")
    assert api.body() == {
        "instance": "SHOP",
        "receiver": "237690000000",
        "text": "Ça va ?",
        "sendsAt": "2027-01-05T10:00:00+01:00",
        "metadata": {"order": 1024},
    }
    assert call.headers["X-API-KEY"] == "key"
    assert call.headers["User-Agent"].startswith("communiktor-python/")


def test_a_key_goes_in_a_header_for_all_that_is_sent() -> None:
    api = Api(*[SENT] * 12)
    wa, key = api.client(), "order 1024"
    wa.messages.text("1", "Hello", idempotency_key=key)
    wa.messages.template("1", "a", "fr", idempotency_key=key)
    wa.messages.image("1", "u", idempotency_key=key)
    wa.messages.video("1", "u", idempotency_key=key)
    wa.messages.audio("1", "u", idempotency_key=key)
    wa.messages.document("1", "u", idempotency_key=key)
    wa.messages.location("1", 1, 2, idempotency_key=key)
    wa.messages.contact("1", {"fullname": "Awa", "phone": "2"}, idempotency_key=key)
    wa.otp.send("1", idempotency_key=key)
    wa.payment_links.create(500, "a", idempotency_key=key)
    wa.request("POST", "/messages/text", {"receiver": "1"}, idempotency_key=key)
    assert [call.headers.get("Idempotency-Key") for call in api.calls] == [key] * 11
    assert not any(b"dempotency" in call.content for call in api.calls)

    wa.messages.text("1", "Hello")
    assert "Idempotency-Key" not in api.calls[11].headers


@pytest.mark.parametrize("key", ["", "commandé", "a\r\nX-Other: 1", "a\n", "a" * 256])
def test_a_key_that_cannot_be_sent_is_refused_before_calling(key: str) -> None:
    api = Api()
    error = caught(lambda: api.client().messages.text("1", "Hello", idempotency_key=key))
    assert "1 to 255" in str(error)
    assert not error.uncertain
    assert api.calls == []


def test_the_first_request_with_a_key_can_still_be_running() -> None:
    api = Api(refusal(409, "Still running"))
    error = caught(lambda: api.client().messages.text("1", "Hello", idempotency_key="a"))
    assert (error.status, error.uncertain) == (409, True)


def test_a_call_can_use_another_number() -> None:
    api = Api(SENT)
    api.client(None).messages.text("1", "Hello", instance="OTHER")
    assert api.body()["instance"] == "OTHER"


def test_says_what_is_missing_before_calling() -> None:
    api = Api()
    assert "API key" in caught(lambda: Communiktor("")).message
    assert "which number" in caught(lambda: api.client(None).messages.text("1", "Hello")).message
    late = datetime(2027, 1, 5, 9)
    assert "time zone" in caught(lambda: api.client().messages.text("1", "Hello", sends_at=late)).message
    assert api.calls == []


def moved(request: httpx.Request) -> httpx.Response:
    """Sends everything elsewhere, but the request for the address of a file."""
    if request.url.host == "other.test":
        raise AssertionError("followed")
    if request.url.path == "/files":
        file = {"url": "x", "expiresAt": "y", "upload": {"url": "https://storage.test/put"}}
        return httpx.Response(200, json={"success": True, "data": file})
    return httpx.Response(307, headers={"Location": "https://other.test/taken"}, json={"success": True})


def test_a_redirect_is_not_followed_even_when_the_http_client_would() -> None:
    client = Communiktor(
        "key", "SHOP", http_client=httpx.Client(transport=httpx.MockTransport(moved), follow_redirects=True)
    )
    calls = (client.account, lambda: client.messages.text("1", "Hello"), lambda: client.files.upload("a.pdf", b"abc"))
    assert [caught(call).status for call in calls] == [307, 307, 307]

    async def visit() -> None:
        http = httpx.AsyncClient(transport=httpx.MockTransport(moved), follow_redirects=True)
        async with AsyncCommuniktor("key", "SHOP", http_client=http) as client:
            for call in (client.account(), client.messages.text("1", "Hello"), client.files.upload("a.pdf", b"abc")):
                with pytest.raises(CommuniktorError) as info:
                    await call
                assert info.value.status == 307

    asyncio.run(visit())


def test_a_path_cannot_name_another_host() -> None:
    api = Api()
    for path in ("@other.test/x", ".other.test/x", ":1@other.test/x", "account", ""):
        refused = caught(lambda path=path: api.client().request("GET", path))  # type: ignore[misc]
        assert (refused.status, refused.uncertain) == (0, False)
        assert 'starts with "/"' in refused.message
    assert api.calls == []


def test_neither_the_key_nor_the_address_of_a_file_is_shown(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    file = {"url": "x", "expiresAt": "y", "upload": {"url": "https://storage.test/put?signature=secret-1"}}
    api = Api((200, file), (200, ""), (200, file), httpx.ConnectError("refused"), httpx.ReadTimeout("late"))
    client = Communiktor("secret-key", "SHOP", http_client=httpx.Client(transport=httpx.MockTransport(api)))
    client.files.upload("a.pdf", b"abc")
    errors = [caught(lambda: client.files.upload("a.pdf", b"abc")), caught(client.account)]
    assert "https://storage.test/put " in caplog.text  # still there, without its signature
    shown = caplog.text + repr(client)
    for error in errors:
        assert (error.__cause__, error.__context__) == (None, None)
        shown += "".join(traceback.format_exception(error))
    assert "secret-" not in shown

    for key in ("secret-key\r\nX-Other: 1", "secret-key\n", "secret-kéy"):
        assert "secret-k" not in caught(lambda key=key: Communiktor(key)).message  # type: ignore[misc]


def test_puts_templates_locations_and_contacts_in_the_shape_of_the_api() -> None:
    api = Api(SENT, SENT, SENT)
    messages = api.client().messages
    messages.template("1", "order_paid", "fr", ["Awa", 1024], header={"text": "Akwa"}, buttons={1: "A-1"})
    messages.location("1", 4.05, 9.7, "Akwa")
    messages.contact("1", {"fullname": "Awa Ndiaye", "phone": "237690000009"})
    assert api.body(0) == {
        "instance": "SHOP",
        "receiver": "1",
        "template": "order_paid",
        "language": "fr",
        "variables": ["Awa", "1024"],
        "header": {"text": "Akwa"},
        "buttons": [{"index": 1, "value": "A-1"}],
    }
    assert api.body(1)["location"] == {"latitude": 4.05, "longitude": 9.7, "name": "Akwa"}
    assert (api.calls[2].url.path, api.body(2)["name"]) == ("/messages/vcard", "Awa Ndiaye")


def test_a_refusal_is_an_error_with_its_status() -> None:
    client = Api(refusal(402, "Your message credit is too low"), (502, "<html>Bad gateway")).client()
    refused = caught(lambda: client.messages.text("1", "Hello"))
    assert (refused.status, refused.message) == (402, "Your message credit is too low")
    assert caught(client.account).message == "Communiktor answered 502."


def test_an_answer_without_an_identifier_is_an_error_that_says_so() -> None:
    error = caught(lambda: Api((200, None)).client().messages.text("1", "Hello"))
    assert error.uncertain and "could not be read" in error.message


def test_a_send_without_an_answer_is_not_repeated() -> None:
    api = Api(httpx.ReadTimeout("late"), httpx.ConnectError("refused"))
    late = caught(lambda: api.client().messages.text("1", "Hello"))
    assert late.status == 0 and late.uncertain and "may have been taken" in late.message
    assert len(api.calls) == 1
    unreached = caught(api.client().account)
    assert not unreached.uncertain and "could not be reached" in unreached.message
    assert [CommuniktorError("", status).uncertain for status in (402, 408, 503, 504)] == [False, True, False, True]


def test_hands_over_a_file_and_gives_its_link() -> None:
    file = {"url": "https://files.test/a.pdf", "expiresAt": "2026-12-30T10:00:00Z"}
    prepared = (201, {**file, "upload": {"method": "PUT", "url": "https://storage.test/put?signature=1"}})
    api = Api(prepared, (200, ""), prepared, (403, "<Error/>"), prepared, httpx.ConnectError("refused"))
    files = api.client().files
    content = "%PDF é".encode()
    assert files.upload("été.pdf", content) == file

    asked, put = api.calls
    assert (asked.url.path, api.body()) == ("/files", {"instance": "SHOP", "filename": "été.pdf", "size": 7})
    assert (put.method, str(put.url), put.content) == ("PUT", "https://storage.test/put?signature=1", content)
    assert (put.headers["Content-Length"], put.headers["Content-Type"]) == ("7", "application/octet-stream")
    assert "X-API-KEY" not in put.headers

    refused = caught(lambda: files.upload("a.pdf", b"abc", instance="OTHER"))
    assert api.body(2)["instance"] == "OTHER"
    assert (refused.status, refused.uncertain) == (403, False)
    assert "could not be sent (403)" in refused.message
    lost = caught(lambda: files.upload("a.pdf", b"abc"))
    assert (lost.status, lost.uncertain) == (0, False)


def test_tells_whether_a_number_is_on_whatsapp() -> None:
    contacts = (
        Api(
            (200, None),
            refusal(400, "The phone number is not registered on WhatsApp."),
            refusal(400, "The instance is not connected"),
        )
        .client()
        .contacts
    )
    assert contacts.check("237690000000") is True
    assert contacts.check("237690000400") is False
    assert "not connected" in caught(lambda: contacts.check("1")).message


def test_codes_leave_from_the_number_of_communiktor_unless_one_is_named() -> None:
    api = Api((200, {}), (200, {}), (200, {"otp": "o", "verified": False, "status": "pending", "attemptsLeft": 4}))
    otp = api.client().otp
    otp.send("237690000000", length=6)
    otp.send("237690000000", instance="SHOP")
    assert api.body(0) == {"receiver": "237690000000", "length": 6}
    assert api.body(1)["instance"] == "SHOP"
    assert otp.verify("o", "000000")["verified"] is False


def pages() -> Api:
    return Api(
        (200, {"messages": [{"id": "b"}], "next_cursor": "c-1"}),
        (200, {"messages": [{"id": "a"}], "next_cursor": None}),
    )


def test_reads_the_received_messages_page_after_page() -> None:
    api = pages()
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert [m["id"] for m in api.client().messages.all_incoming("237690000009", since=since)] == ["b", "a"]
    assert dict(api.calls[1].url.params) == {
        "instance": "SHOP",
        "phone": "237690000009",
        "since": "2026-12-01T00:00:00+00:00",
        "limit": "100",
        "cursor": "c-1",
    }


def test_the_asynchronous_client_does_the_same() -> None:
    async def visit() -> None:
        api = pages()
        api.answers.insert(0, SENT)
        http = httpx.AsyncClient(transport=httpx.MockTransport(api))
        async with AsyncCommuniktor("key", "SHOP", http_client=http) as client:
            assert await client.messages.text("1", "Hello") == "m-1"
            assert [m["id"] async for m in client.messages.all_incoming()] == ["b", "a"]
        assert http.is_closed

    asyncio.run(visit())
