import asyncio
import json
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
