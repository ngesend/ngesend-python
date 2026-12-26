# ngesend Python SDK

Official Python SDK (`sync` and `async`) for the [ngesend](https://ngesend.dev) transactional email API.

- **Zero external dependencies**: pure Python standard library (`Python >= 3.9`).
- **Sync & Async clients**: `Ngesend` for Django/Flask/scripts, `AsyncNgesend` for FastAPI/asyncio.
- **Full type annotations**: ships with `py.typed` (`TypedDict` & `Literal` definitions for VS Code, Pyright, and Mypy).
- **Webhook verification included**: constant-time `HMAC-SHA256` signature check (`v1,<base64>`) with 5-minute replay protection.

## Installation

```bash
pip install ngesend
# or with uv
uv add ngesend
```

## Quickstart (Sync)

Set `NGESEND_API_KEY` in your environment (or pass `api_key="ns_live_..."` explicitly):

```python
from ngesend import Ngesend

client = Ngesend()  # reads NGESEND_API_KEY (or RESEND_API_KEY fallback)

email = client.emails.send(
    {
        "from": "Acme <no-reply@acme.dev>",
        "to": ["user@example.com"],
        "subject": "Your OTP code is 482910",
        "html": "<p>Enter <strong>482910</strong> within 5 minutes.</p>",
        "text": "Enter 482910 within 5 minutes.",
    },
    idempotency_key="otp-user-123-20261226",
)

print("Queued email ID:", email["id"])
```

You can also pass keyword arguments directly to `send(...)`:

```python
email = client.emails.send(
    from_="Acme <no-reply@acme.dev>",
    to="user@example.com",
    subject="Welcome to Acme",
    html="<h1>Hello!</h1>",
)
```

## Async Usage (FastAPI / asyncio)

```python
from fastapi import FastAPI
from ngesend import AsyncNgesend

app = FastAPI()
ngesend = AsyncNgesend()


@app.post("/signup")
async def signup(email: str):
    sent = await ngesend.emails.send(
        from_="Acme <no-reply@acme.dev>",
        to=[email],
        subject="Verify your email",
        html="<p>Thanks for signing up!</p>",
    )
    return {"email_id": sent["id"]}
```

## Attachments, Templates & Scheduled Delivery

- `attachments`: accepts `bytes`, `bytearray`, or pre-encoded Base64 `str` and converts raw bytes automatically.
- `scheduled_at`: accepts Python `datetime` objects (converted to UTC RFC3339) or ISO-8601 strings up to 30 days ahead.
- `template_id` + `variables`: render stored templates with `{{variable}}` placeholders.

```python
from datetime import datetime, timedelta, timezone
from pathlib import Path

pdf_bytes = Path("invoice-412.pdf").read_bytes()
send_time = datetime.now(timezone.utc) + timedelta(hours=2)

queued = client.emails.send(
    {
        "from": "Billing <billing@acme.dev>",
        "to": ["customer@example.com"],
        "reply_to": "support@acme.dev",
        "template_id": "3c7f8d2a-0000-4000-8000-123456789abc",
        "variables": {"customer_name": "Budi", "invoice_no": "INV-412"},
        "scheduled_at": send_time,
        "attachments": [
            {
                "filename": "invoice-412.pdf",
                "content": pdf_bytes,
                "content_type": "application/pdf",
            }
        ],
    }
)
```

## Error Handling

By default (`raise_on_error=True`), non-2xx API responses raise `NgesendError` with typed attributes (`status_code`, `code`, `message`, `retry_after`):

```python
from ngesend import Ngesend, NgesendError

client = Ngesend()

try:
    client.emails.send(
        from_="no-reply@acme.dev",
        to="user@example.com",
        subject="Hello",
        text="Hi!",
    )
except NgesendError as err:
    print(err.code, err.status_code, err.message, err.retry_after)
```

Prefer `{ "data": ..., "error": ... }` tuples without exceptions? Initialize with `raise_on_error=False`:

```python
safe_client = Ngesend(raise_on_error=False)
res = safe_client.emails.send(
    from_="no-reply@acme.dev",
    to="user@example.com",
    subject="Hello",
    text="Hi!",
)
if res["error"]:
    print("Failed:", res["error"]["name"], res["error"]["message"])
else:
    print("Sent:", res["data"]["id"])
```

## Verifying Webhooks

Verify `webhook-id`, `webhook-timestamp`, and `webhook-signature` (`v1,<base64>`) headers in constant time:

```python
import os
from fastapi import FastAPI, HTTPException, Request
from ngesend import NgesendWebhookSignatureError, construct_webhook_event

app = FastAPI()


@app.post("/webhooks/ngesend")
async def handle_ngesend_webhook(request: Request):
    raw_body = await request.body()
    try:
        event = construct_webhook_event(
            raw_body=raw_body,
            headers=request.headers,
            secret=os.environ["NGESEND_WEBHOOK_SECRET"],
        )
    except NgesendWebhookSignatureError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if event["type"] == "email.bounced":
        print("Bounced email:", event["data"]["email_id"])

    return {"ok": True}
```

## Resources Covered

- `client.emails`: `send`, `get`, `list`, `update`, `cancel`
- `client.batch`: `send` (atomic batch up to 100 emails)
- `client.domains`: `create`, `list`, `get`, `verify`, `remove` / `delete`
- `client.api_keys`: `create`, `list`, `remove` / `delete`
- `client.webhooks`: `create`, `list`, `get`, `update`, `remove` / `delete`, `verify`, `construct_event`
- `client.templates`: `create`, `list`, `get`, `update`, `remove` / `delete`

## License

MIT
