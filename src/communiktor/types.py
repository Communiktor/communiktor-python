"""What the API gives back. The names are those of the documentation."""

from __future__ import annotations

import sys
from typing import Any, Literal, TypedDict

if sys.version_info >= (3, 11):
    from typing import NotRequired
else:
    from typing_extensions import NotRequired

EventName = Literal[
    "message.incoming",
    "message.sent",
    "message.sent.failed",
    "message.received",
    "message.read",
    "call.received",
    "instance.connected",
    "instance.disconnected",
    "instance.stopped",
    "instance.qr.generated",
    "instance.pair.code.generated",
    "payment.completed",
    "ai.handoff",
]


class Credit(TypedDict):
    balance: float
    currency: str


class Account(TypedDict):
    team: str
    credit: Credit
    otpService: bool
    paymentLinks: bool


class Instance(TypedDict):
    instance: str
    name: str
    phone: str | None
    type: Literal["linked", "official"]
    """official: the WhatsApp API of Meta, which needs a template to write first."""
    status: str
    active: bool
    """False when its subscription ended: it does not send anymore."""


class TemplateHeader(TypedDict):
    type: str
    text: str | None
    takes: Literal["url", "text"] | None


class TemplateButton(TypedDict):
    index: int
    type: str
    text: str | None
    url: str | None
    takesValue: bool


class TemplateField(TypedDict):
    key: str
    label: str
    example: str | None
    required: bool


class Template(TypedDict):
    template: str
    language: str
    category: str
    body: str | None
    variables: int
    """How many values to give in ``variables``."""
    header: TemplateHeader | None
    footer: str | None
    buttons: list[TemplateButton]
    fields: list[TemplateField]
    """What to ask for this template, to build a form. The answers go in ``values``, by key."""


class Group(TypedDict):
    id: str
    subject: str
    size: int


class About(TypedDict):
    text: str
    setAt: str | None


class Profile(TypedDict):
    phone: str
    onWhatsApp: bool
    name: str | None
    picture: str | None
    about: About | None
    business: dict[str, Any] | None


class Header(TypedDict, total=False):
    """For the header of a template that changes: its text, or the link of its file."""

    text: str
    url: str
    filename: str


class ContactCard(TypedDict):
    fullname: str
    phone: str
    waid: NotRequired[str]
    organization: NotRequired[str]
    title: NotRequired[str]
    email: NotRequired[str]
    url: NotRequired[str]
    address: NotRequired[str]
    note: NotRequired[str]


class Otp(TypedDict):
    otp: str
    """Give it to ``verify`` with the code typed."""
    receiver: str
    expiresAt: str
    maxAttempts: int
    sender: Literal["shared", "instance"]
    message: str
    cost: float | None


class OtpResult(TypedDict):
    otp: str
    verified: bool
    status: str
    """verified, pending (wrong, with tries left), expired, too_many_attempts, replaced."""
    attemptsLeft: int


class UploadedFile(TypedDict):
    url: str
    """To give to a message, or to the header of a template."""
    expiresAt: str
    """The link works until then: do not schedule a message later."""


class CreatedPaymentLink(TypedDict):
    link: str
    code: str
    url: str
    status: str
    amount: int
    currency: str
    description: str
    receiver: str | None
    expiresAt: str
    sent: bool
    """Whether the link left on WhatsApp."""
    message: str | None
    reason: str | None
    """Why it did not leave."""


class PaymentLink(TypedDict):
    link: str
    code: str
    url: str
    status: str
    """open, paid, expired or cancelled."""
    amount: int
    currency: str
    description: str
    receiver: str | None
    paidAt: str | None
    expiresAt: str
    metadata: dict[str, Any] | None


class Media(TypedDict):
    url: str | None
    expires_at: str | None
    mime: str | None
    size: int | None
    file_name: str | None


class IncomingMessage(TypedDict):
    id: str
    type: Literal["text", "image", "video", "audio", "document", "location", "vcard"]
    text: str
    mime: str | None
    sender: str | None
    name: str | None
    timestamp: str
    reply_to: str | None
    media: Media | None
    location: dict[str, Any] | None
    contact: dict[str, Any] | None


class IncomingPage(TypedDict):
    messages: list[IncomingMessage]
    next_cursor: str | None
    """None on the last page."""


class CreatedWebhook(TypedDict):
    webhook: str
    url: str
    events: list[EventName]
    secret: str
    """Signs the events of this address: keep it for ``verify_webhook``."""


class Webhook(TypedDict):
    webhook: str
    url: str
    events: list[EventName]
    source: str
    lost: int
    createdAt: str


class Event(TypedDict):
    event: EventName
    instance: str
    data: Any
