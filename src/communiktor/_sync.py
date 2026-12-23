# Written by scripts/unasync.py from _async.py: change that one.
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from types import TracebackType
from typing import Any, Literal, cast

import httpx

from . import _shared
from ._shared import Date
from .errors import CommuniktorError
from .types import (
    Account,
    ContactCard,
    CreatedPaymentLink,
    CreatedWebhook,
    EventName,
    Group,
    Header,
    IncomingMessage,
    IncomingPage,
    Instance,
    Otp,
    OtpResult,
    PaymentLink,
    Profile,
    Template,
    UploadedFile,
    Webhook,
)

Metadata = Mapping[str, Any]
# Named here: inside a class that has a method "list", list[...] would be that method.
InstanceList = list[Instance]
TemplateList = list[Template]
GroupList = list[Group]
WebhookList = list[Webhook]


class Communiktor:
    """The Communiktor API.

    ``instance`` is the number used when a call names none, and ``timeout`` the
    seconds to wait for an answer.
    """

    def __init__(
        self,
        api_key: str,
        instance: str | None = None,
        *,
        timeout: float = 30,
        base_url: str = "https://api.communiktor.com",
        http_client: httpx.Client | None = None,
    ) -> None:
        self._headers = _shared.headers(api_key)
        self._instance = instance
        self._timeout = timeout
        self._base_url = base_url.rstrip("/")
        self._http = http_client or httpx.Client()
        self.messages = Messages(self)
        self.files = Files(self)
        self.otp = OtpCodes(self)
        self.payment_links = PaymentLinks(self)
        self.contacts = Contacts(self)
        self.instances = Instances(self)
        self.templates = Templates(self)
        self.groups = Groups(self)
        self.webhooks = Webhooks(self)

    def account(self) -> Account:
        """Your team and its credit. The simplest way to check a key."""
        return cast(Account, self.request("GET", "/account"))

    def instance_or(self, instance: str | None) -> str:
        """The number to use: the one given, or the one of the client."""
        used = instance or self._instance
        if not used:
            raise CommuniktorError("Say which number to use: give `instance` to this call or to the client.")
        return used

    def request(
        self,
        method: Literal["GET", "POST", "DELETE"],
        path: str,
        values: Mapping[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> Any:
        """Any call of the API, for what has no method here yet. Gives the ``data`` of the answer.

        A call is never repeated by itself: a message could leave twice. With an
        ``idempotency_key`` of yours, the same request is done once (24 hours).
        """
        if not path.startswith("/"):
            # Anything else could name another host, and give it the key: "@other.com".
            raise CommuniktorError('A path starts with "/", such as /account.')
        headers = {**self._headers, **_shared.key_header(idempotency_key)}
        cleaned = _shared.clean(values or {})
        given: dict[str, Any] = {"json": cleaned} if method == "POST" else {"params": cleaned}
        try:
            response = self._http.request(
                method,
                self._base_url + path,
                headers=headers,
                timeout=self._timeout,
                follow_redirects=False,  # The key and the message would go to another host.
                **given,
            )
        except httpx.TransportError as error:
            lost = _shared.no_answer(error)
        else:
            return _shared.read(response)
        raise lost  # Out of the except, without the error of httpx: it holds the key.

    def _store(self, url: str, content: bytes) -> None:
        """Sends a file to the address the API gave for it: straight to the storage, without the API key."""
        try:
            with _shared.address_not_logged():
                response = self._http.put(
                    url,
                    content=content,
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=_shared.upload_timeout(self._timeout, content),
                    follow_redirects=False,
                )
        except httpx.TransportError as error:
            lost = _shared.not_sent(_shared.reason(error))
        else:
            if response.is_success:
                return
            lost = _shared.not_sent(str(response.status_code), response.status_code)
        raise lost  # Out of the except too: the error of httpx holds the address.

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Communiktor:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()


class _Resource:
    def __init__(self, client: Communiktor) -> None:
        self._client = client

    def _call(
        self,
        method: Literal["GET", "POST", "DELETE"],
        path: str,
        instance: str | None,
        values: Mapping[str, Any] = {},
        idempotency_key: str | None = None,
    ) -> Any:
        """A call about one number."""
        values = {"instance": self._client.instance_or(instance), **values}
        return self._client.request(method, path, values, idempotency_key=idempotency_key)


class Messages(_Resource):
    """Each send gives the identifier of the message, found again in the webhooks.

    All of them take:

    - ``receiver``: a phone number with its country code (237690000000), or the id of a group with ``group=True``;
    - ``instance``: the number that sends, the one of the client by default;
    - ``sends_at``: sends later, a ``datetime`` with a time zone or an ISO 8601 text;
    - ``reply_to``: the message this one answers, the id of a received or of a sent one;
    - ``metadata``: yours, given back in the webhooks of this message;
    - ``idempotency_key``: yours, 1 to 255 characters such as an order number. For 24 hours,
      the same message with the same key leaves once.
    """

    def _send(
        self,
        kind: str,
        instance: str | None,
        sends_at: Date | None,
        reply_to: str | None,
        metadata: Metadata | None,
        group: bool,
        idempotency_key: str | None,
        values: Mapping[str, Any],
    ) -> str:
        common = {"sendsAt": sends_at, "replyTo": reply_to, "metadata": metadata, "group": group or None}
        data = self._call("POST", f"/messages/{kind}", instance, {**values, **common}, idempotency_key)
        if not data or not data.get("message"):
            raise CommuniktorError(
                "The answer could not be read. The message may have left: check before you send it again.", 200
            )
        return cast(str, data["message"])

    def text(
        self,
        receiver: str,
        text: str,
        *,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        values = {"receiver": receiver, "text": text}
        return self._send("text", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def template(
        self,
        receiver: str,
        template: str,
        language: str,
        variables: Sequence[str | int | float] = (),
        *,
        header: Header | None = None,
        buttons: Mapping[int, str] | None = None,
        values: Mapping[str, str | int | float] | None = None,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        idempotency_key: str | None = None,
    ) -> str:
        """A template approved by Meta. Official numbers only: the way to write first to someone.

        ``variables`` are the values of {{1}}, {{2}}... in the text, and
        ``buttons`` those of the buttons that change, by position: ``{0: "A-1024"}``.
        Instead of these and of ``header``, ``values`` takes a value for each of
        the ``fields`` of the template, by its key: ``{"body_1": "Awa"}``.
        """
        body = {
            "receiver": receiver,
            "template": template,
            "language": language,
            "variables": [str(value) for value in variables] or None,
            "header": header,
            "buttons": [{"index": index, "value": value} for index, value in (buttons or {}).items()] or None,
            "values": values or None,
        }
        return self._send("template", instance, sends_at, reply_to, metadata, False, idempotency_key, body)

    def image(
        self,
        receiver: str,
        url: str,
        caption: str | None = None,
        *,
        view_once: bool | None = None,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        """``url`` is the public link of the file. With ``view_once``, the receiver can open it only once."""
        values = {"receiver": receiver, "url": url, "caption": caption, "viewOnce": view_once}
        return self._send("image", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def video(
        self,
        receiver: str,
        url: str,
        caption: str | None = None,
        *,
        as_gif: bool | None = None,
        as_note: bool | None = None,
        view_once: bool | None = None,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        """``as_gif`` plays in a loop without sound, ``as_note`` makes a round video note."""
        values = {
            "receiver": receiver,
            "url": url,
            "caption": caption,
            "asGif": as_gif,
            "asNote": as_note,
            "viewOnce": view_once,
        }
        return self._send("video", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def audio(
        self,
        receiver: str,
        url: str,
        *,
        as_note: bool | None = None,
        view_once: bool | None = None,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        """``as_note`` makes a voice note."""
        values = {"receiver": receiver, "url": url, "asNote": as_note, "viewOnce": view_once}
        return self._send("audio", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def document(
        self,
        receiver: str,
        url: str,
        filename: str | None = None,
        caption: str | None = None,
        *,
        view_once: bool | None = None,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        """``filename`` is the name shown to the receiver."""
        values = {"receiver": receiver, "url": url, "filename": filename, "caption": caption, "viewOnce": view_once}
        return self._send("document", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def location(
        self,
        receiver: str,
        latitude: float,
        longitude: float,
        name: str | None = None,
        address: str | None = None,
        *,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        place = _shared.clean({"latitude": latitude, "longitude": longitude, "name": name, "address": address})
        values = {"receiver": receiver, "location": place}
        return self._send("location", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def contact(
        self,
        receiver: str,
        contact: ContactCard,
        name: str | None = None,
        *,
        instance: str | None = None,
        sends_at: Date | None = None,
        reply_to: str | None = None,
        metadata: Metadata | None = None,
        group: bool = False,
        idempotency_key: str | None = None,
    ) -> str:
        """``name`` is shown on the message: the full name of the contact by default."""
        values = {"receiver": receiver, "name": name or contact["fullname"], "contact": contact}
        return self._send("vcard", instance, sends_at, reply_to, metadata, group, idempotency_key, values)

    def cancel(self, message: str, *, instance: str | None = None) -> None:
        """Cancels a scheduled message. Refused with 404 once it left."""
        self._call("POST", "/messages/cancel", instance, {"message": message})

    def incoming(
        self,
        phone: str | None = None,
        *,
        since: Date | None = None,
        until: Date | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        instance: str | None = None,
    ) -> IncomingPage:
        """One page of the messages received in the last 30 days, the newest first.

        ``limit`` goes from 1 to 100 (50 by default), and ``cursor`` is the ``next_cursor`` of the page before.
        """
        values = {"phone": phone, "since": since, "until": until, "limit": limit, "cursor": cursor}
        return cast(IncomingPage, self._call("GET", "/messages/incoming", instance, values))

    def all_incoming(
        self,
        phone: str | None = None,
        *,
        since: Date | None = None,
        until: Date | None = None,
        instance: str | None = None,
    ) -> Iterator[IncomingMessage]:
        """All of them, page after page."""
        cursor: str | None = None
        while True:
            page = self.incoming(phone, since=since, until=until, limit=100, cursor=cursor, instance=instance)
            for message in page["messages"]:
                yield message
            cursor = page["next_cursor"]
            if not cursor:
                return


class Files(_Resource):
    """Files that have no public link: made by your program, or kept in a private folder."""

    def upload(self, filename: str, content: bytes, *, instance: str | None = None) -> UploadedFile:
        """Hands over a file, 60 MB at most, and gives its ``url``, for a message or the header of a template.

        The link works for 7 days. The extension of ``filename`` says what the file is.
        """
        file = self._call("POST", "/files", instance, {"filename": filename, "size": len(content)})
        self._client._store(file["upload"]["url"], content)
        return {"url": file["url"], "expiresAt": file["expiresAt"]}


class OtpCodes(_Resource):
    """Verification codes.

    They leave from the number of Communiktor, unless you name one of yours: the
    number of the client is not used here.
    """

    def send(
        self,
        receiver: str,
        *,
        instance: str | None = None,
        length: int | None = None,
        expires_in: int | None = None,
        max_attempts: int | None = None,
        language: str | None = None,
        brand: str | None = None,
        message: str | None = None,
        template: str | None = None,
        metadata: Metadata | None = None,
        idempotency_key: str | None = None,
    ) -> Otp:
        """Sends a code: ``length`` digits (6), valid ``expires_in`` seconds (600), with ``max_attempts`` tries (5).

        ``brand`` and ``message`` (your text, with {code}) are for linked
        numbers, ``template`` for official ones. For 24 hours, the same request
        with the same ``idempotency_key``, yours, sends one code.
        """
        values = {
            "receiver": receiver,
            "instance": instance,
            "length": length,
            "expiresIn": expires_in,
            "maxAttempts": max_attempts,
            "language": language,
            "brand": brand,
            "message": message,
            "template": template,
            "metadata": metadata,
        }
        return cast(Otp, self._client.request("POST", "/otp/send", values, idempotency_key=idempotency_key))

    def verify(self, otp: str, code: str) -> OtpResult:
        """A wrong code is not an error: look at ``verified``."""
        return cast(OtpResult, self._client.request("POST", "/otp/verify", {"otp": otp, "code": code}))


class PaymentLinks(_Resource):
    def create(
        self,
        amount: int,
        description: str,
        receiver: str | None = None,
        *,
        instance: str | None = None,
        expires_in_days: int | None = None,
        confirmation_message: str | None = None,
        send: bool | None = None,
        metadata: Metadata | None = None,
        idempotency_key: str | None = None,
    ) -> CreatedPaymentLink:
        """Creates a mobile money link and, when it has a receiver, sends it.

        ``amount`` is in CFA francs (XAF). ``confirmation_message`` is sent to
        the customer once paid, and ``send=False`` creates the link without sending it.
        For 24 hours, the same request with the same ``idempotency_key``, yours, makes one link.
        """
        values = {
            "amount": amount,
            "description": description,
            "receiver": receiver,
            "expiresInDays": expires_in_days,
            "confirmationMessage": confirmation_message,
            "send": send,
            "metadata": metadata,
        }
        return cast(CreatedPaymentLink, self._call("POST", "/payment-links", instance, values, idempotency_key))

    def get(self, link: str, *, instance: str | None = None) -> PaymentLink:
        """By its identifier or its code."""
        return cast(PaymentLink, self._call("GET", "/payment-links", instance, {"link": link}))


class Contacts(_Resource):
    def check(self, phone: str, *, instance: str | None = None) -> bool:
        """Whether a number is on WhatsApp."""
        try:
            self._call("POST", "/contacts/check", instance, {"phone": phone})
        except CommuniktorError as error:
            if error.status == 400 and "not registered on whatsapp" in error.message.lower():
                return False
            raise
        return True

    def info(self, phone: str, *, instance: str | None = None) -> Profile:
        """What WhatsApp shows of a number: picture, about text, business."""
        return cast(Profile, self._call("POST", "/contacts/info", instance, {"phone": phone}))

    def save(self, phone: str, firstname: str, lastname: str, *, instance: str | None = None) -> None:
        """Adds a contact to the address book of the number, or changes its name."""
        values = {"phone": phone, "firstname": firstname, "lastname": lastname}
        self._call("POST", "/contacts/push", instance, values)

    def delete(self, phone: str, *, instance: str | None = None) -> None:
        self._call("POST", "/contacts/delete", instance, {"phone": phone})


class Instances(_Resource):
    def list(self) -> InstanceList:
        """The numbers of your team."""
        return cast(InstanceList, (self._client.request("GET", "/instances"))["instances"])

    def start(self, instance: str | None = None) -> None:
        self._call("POST", "/instances/start", instance)

    def restart(self, instance: str | None = None) -> None:
        self._call("POST", "/instances/restart", instance)

    def stop(self, instance: str | None = None) -> None:
        """Stops it. Its link with WhatsApp is kept."""
        self._call("POST", "/instances/stop", instance)

    def disconnect(self, instance: str | None = None) -> None:
        """Logs it out of WhatsApp: it must be linked again."""
        self._call("POST", "/instances/disconnect", instance)

    def qr(self, instance: str | None = None) -> str:
        """The content of the QR code to scan. It changes about every 20 seconds."""
        return cast(str, (self._call("GET", "/instances/qr", instance))["qrCode"])

    def pairing_code(self, phone: str, instance: str | None = None) -> str:
        """The code to type in WhatsApp instead of scanning."""
        return cast(str, (self._call("POST", "/instances/code", instance, {"phone": phone}))["code"])


class Templates(_Resource):
    def list(self, instance: str | None = None) -> TemplateList:
        """The approved templates of an official number, with what each one takes."""
        return cast(TemplateList, (self._call("GET", "/templates", instance))["templates"])


class Groups(_Resource):
    def list(self, instance: str | None = None) -> GroupList:
        """The groups of a number. Send to one with its id and ``group=True``."""
        return cast(GroupList, self._call("GET", "/groups", instance))


class Webhooks(_Resource):
    """The addresses that receive the events. To read an event, see ``verify_webhook``."""

    def create(
        self, url: str, events: Sequence[EventName], *, source: str | None = None, instance: str | None = None
    ) -> CreatedWebhook:
        """Adds an address. The same ``url`` again changes its events and keeps its secret."""
        values = {"url": url, "events": [*events], "source": source}
        return cast(CreatedWebhook, self._call("POST", "/webhooks", instance, values))

    def list(self, instance: str | None = None) -> WebhookList:
        """The addresses added with the API."""
        return cast(WebhookList, (self._call("GET", "/webhooks", instance))["webhooks"])

    def delete(self, webhook: str, *, instance: str | None = None) -> None:
        self._call("DELETE", "/webhooks", instance, {"webhook": webhook})
