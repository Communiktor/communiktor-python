# Communiktor for Python

Send and receive WhatsApp messages, verification codes and mobile money payment links with the [Communiktor](https://communiktor.com) API.

It needs Python 3.10 or later, is fully typed, and has a synchronous and an asynchronous client.

```sh
pip install communiktor
```

## Send a message

Create an API key in your dashboard, and copy the identifier of the number that sends (such as `BUV3WTC`).

```python
import os

from communiktor import Communiktor

wa = Communiktor(os.environ["COMMUNIKTOR_API_KEY"], instance="BUV3WTC")

id = wa.messages.text("237690000000", "Your order is ready.")
```

The receiver is a phone number with its country code. You get the identifier of the message, found again in the webhooks.

Every kind of message takes the same options:

```python
from datetime import datetime
from zoneinfo import ZoneInfo

reminder = wa.messages.text(
    "237690000000",
    "See you tomorrow at 9.",
    sends_at=datetime(2027, 1, 5, 9, tzinfo=ZoneInfo("Africa/Douala")),  # sends later
    metadata={"booking": 42},  # given back in the webhooks
)

wa.messages.cancel(reminder)  # as long as it has not left
```

## Files, places and contacts

```python
to = "237690000000"

wa.messages.image(to, "https://example.com/dress.jpg", "The blue one")
wa.messages.document(to, "https://example.com/invoice.pdf", "invoice.pdf")
wa.messages.audio(to, "https://example.com/voice.ogg", as_note=True)
wa.messages.location(to, 4.05, 9.7, "Our shop")
wa.messages.contact(to, {"fullname": "Awa Ndiaye", "phone": "237690000009"})
```

There is also `video`. The link of a file must be public. If yours has none, because your program makes it or keeps it in a private folder, hand it over first:

```python
from pathlib import Path

file = wa.files.upload("invoice.pdf", Path("/private/invoice.pdf").read_bytes())

wa.messages.document("237690000000", file["url"], "invoice.pdf")
```

It takes 60 MB at most, and its link works for 7 days, also in the header of a template.

## The official WhatsApp API

A number of yours is either linked to a WhatsApp app, or on Meta's [official WhatsApp API](https://docs.communiktor.com/docs/official-api). You use the same calls with both, and `wa.instances.list()` tells which is which: its type is `linked` or `official`.

With an official number:

- **You write freely for 24 hours after the last message of a customer.** To write first, or later than that, send a template approved by Meta. Any other message is accepted, then fails: the reason comes in the `message.sent.failed` event.
- **Messages are paid from your message credit.** When it is too low, the API answers 402.
- **Contacts, groups, QR and pairing codes are for linked numbers only.** The API refuses them with a 400.

`wa.templates.list()` gives the approved templates and what each one takes. This one has two variables, a document in its header and a button that changes:

```python
wa.messages.template(
    "237690000000",
    "invoice_ready",
    "en",
    ["Awa", 1024],
    header={"url": "https://example.com/invoice.pdf", "filename": "invoice.pdf"},  # or {"text": "…"}
    buttons={0: "A-1024"},  # the end of its link
)
```

When your users choose the template, show one input for each of its `fields`, then send the answers in `values` by key, instead of the variables, the header and the buttons: `values={"body_1": "Awa", "body_2": 1024}`.

## Verification codes

```python
code = wa.otp.send("237690000000", length=6)
# Keep code["otp"] in the session of the visitor, with the number.

result = wa.otp.verify(code["otp"], "482913")
if result["verified"]:
    print("The number is theirs.")
```

The code leaves from Communiktor's number. Add `instance=` to send it from yours. A wrong code is not an error: look at `verified`.

Keep the identifier of the code on your server with the number it was sent to, in the session for example, and never take them from the browser: someone could confirm their own number and claim another.

## Payment links

```python
link = wa.payment_links.create(
    15000,  # XAF
    "2 chargers",
    receiver="237690000000",  # leave it out to share link["url"] yourself
)

status = wa.payment_links.get(link["link"])["status"]  # open, paid, expired or cancelled
```

## Receive messages and events

Add the address of your server on the page of your number, or with `wa.webhooks.create()`, and keep its secret. `verify_webhook` checks that an event comes from Communiktor. It needs the body exactly as it was received. With FastAPI:

```python
from fastapi import FastAPI, HTTPException, Request

from communiktor import SignatureError, verify_webhook

app = FastAPI()


@app.post("/communiktor")
async def receive(request: Request) -> None:
    signature = request.headers.get("X-Communiktor-Signature")
    try:
        event = verify_webhook(await request.body(), signature, os.environ["COMMUNIKTOR_WEBHOOK_SECRET"])
    except SignatureError:
        raise HTTPException(401) from None

    if event["event"] == "message.incoming":
        message = event["data"]["message"]
        print(message["sender"], message["text"])
```

With Flask the body is `request.get_data()`, with Django `request.body`.

No server? Read what you received in the last 30 days:

```python
for message in wa.messages.all_incoming(since="2027-01-01T00:00:00Z"):
    print(message["sender"], message["text"])
```

## Asynchronous

The same methods, with `await`:

```python
from communiktor import AsyncCommuniktor


async def remind(numbers: list[str]) -> None:
    async with AsyncCommuniktor(os.environ["COMMUNIKTOR_API_KEY"], instance="BUV3WTC") as wa:
        for number in numbers:
            await wa.messages.text(number, "See you tomorrow at 9.")
```

## Errors

```python
from communiktor import CommuniktorError

try:
    wa.messages.text("237690000000", "Hello")
except CommuniktorError as error:
    print(error.status, error)
```

| Status | Meaning |
|---|---|
| 0 | No answer from Communiktor. |
| 400 | Refused, and the message says why. |
| 401 | Wrong key or number, or no active subscription. |
| 402 | Not enough message credit. |
| 404 | Not found, or already sent. |
| 409 | The first request with the same key is still running: wait, then send it again. |
| 422 | A value is missing or wrong, or the key was used for something else. |
| 429, 503 | Too many requests, or too busy: wait, then send it again. |

The library never sends a request again by itself. When the answer is lost, look at `error.uncertain`: when it is true, the message may have left without us knowing; when it is false, nothing left.

### Send it again without sending it twice

Give the message a key of yours, 1 to 255 characters. For 24 hours, the same message with the same key leaves once, so you can send it again after a lost answer:

```python
import time


def send() -> str:
    return wa.messages.text("237690000000", "Order 1024 is ready.", idempotency_key="order-1024-ready")


try:
    send()
except CommuniktorError as error:
    if not error.uncertain:
        raise
    time.sleep(2)
    send()  # if the first one left, nothing more leaves
```

`wa.otp.send` and `wa.payment_links.create` take one too. Take a new key for each new message: the same one with another content is refused with 422.

## Also

`wa.contacts` checks whether a number is on WhatsApp and reads its profile, `wa.instances` links and restarts your numbers, `wa.groups` lists the groups, and `wa.account()` gives your credit. Any call takes another number with `instance=`. For what has no method here yet, use `wa.request("POST", "/path", {...})`.

Full documentation: [docs.communiktor.com](https://docs.communiktor.com)

## License

MIT
