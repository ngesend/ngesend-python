from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Optional, Sequence, Tuple, Union

from .errors import NgesendWebhookSignatureError
from .types import HeaderBag, WebhookEventPayload

DEFAULT_TOLERANCE_SECONDS = 300


def _extract_first_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, str):
        return val
    if isinstance(val, (bytes, bytearray)):
        return val.decode("utf-8", errors="replace")
    if isinstance(val, Sequence) and len(val) > 0:
        first = val[0]
        if isinstance(first, str):
            return first
        if isinstance(first, (bytes, bytearray)):
            return first.decode("utf-8", errors="replace")
    return None


def _read_header(headers: HeaderBag, target_name: str) -> Optional[str]:
    lower = target_name.lower()

    if hasattr(headers, "get") and callable(getattr(headers, "get")):
        direct = headers.get(target_name)  # type: ignore[union-attr]
        if direct is None:
            direct = headers.get(lower)  # type: ignore[union-attr]
        extracted = _extract_first_str(direct)
        if extracted is not None:
            return extracted

    if hasattr(headers, "items") and callable(getattr(headers, "items")):
        for key, val in headers.items():  # type: ignore[union-attr]
            if isinstance(key, str) and key.lower() == lower:
                return _extract_first_str(val)
    elif isinstance(headers, Sequence):
        for item in headers:
            if isinstance(item, Tuple) and len(item) == 2:
                key, val = item
                if isinstance(key, str) and key.lower() == lower:
                    return _extract_first_str(val)

    return None


def _normalize_raw_body(
    raw_body: Union[str, bytes, bytearray, memoryview],
) -> Optional[str]:
    if isinstance(raw_body, str):
        return raw_body
    if isinstance(raw_body, (bytes, bytearray, memoryview)):
        try:
            return bytes(raw_body).decode("utf-8")
        except UnicodeDecodeError:
            return None
    return None


def verify_webhook_signature(
    raw_body: Union[str, bytes, bytearray, memoryview],
    headers: HeaderBag,
    secret: str,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now_seconds: Optional[int] = None,
) -> bool:
    """
    Verify an incoming ngesend webhook request using constant-time HMAC-SHA256
    across ``{webhook-id}.{webhook-timestamp}.{raw_body}`` with a 5-minute default
    replay window.
    """
    if not isinstance(secret, str):
        return False
    trimmed_secret = secret.strip()
    if not trimmed_secret:
        return False

    msg_id_raw = _read_header(headers, "webhook-id")
    ts_header_raw = _read_header(headers, "webhook-timestamp")
    sig_header_raw = _read_header(headers, "webhook-signature")

    if not msg_id_raw or not ts_header_raw or not sig_header_raw:
        return False

    msg_id = msg_id_raw.strip()
    ts_raw = ts_header_raw.strip()
    sig_header = sig_header_raw.strip()

    if not msg_id or not ts_raw or not sig_header:
        return False

    if not ts_raw.isascii() or not ts_raw.isdigit():
        return False
    ts = int(ts_raw)
    if ts <= 0:
        return False

    if tolerance_seconds > 0:
        now = int(now_seconds if now_seconds is not None else time.time())
        if abs(now - ts) > tolerance_seconds:
            return False

    body_str = _normalize_raw_body(raw_body)
    if body_str is None:
        return False

    signed_payload = f"{msg_id}.{ts_raw}.{body_str}".encode("utf-8")
    digest = hmac.new(
        trimmed_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).digest()
    computed = base64.b64encode(digest).decode("ascii")

    matched = False
    for token in sig_header.split():
        if not token.startswith("v1,"):
            continue
        candidate = token[3:]
        if candidate and hmac.compare_digest(computed, candidate):
            matched = True

    return matched


def construct_webhook_event(
    raw_body: Union[str, bytes, bytearray, memoryview],
    headers: HeaderBag,
    secret: str,
    *,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now_seconds: Optional[int] = None,
) -> WebhookEventPayload:
    """
    Verify the webhook signature and parse the raw JSON payload into a
    ``WebhookEventPayload`` dict. Raises ``NgesendWebhookSignatureError`` on failure.
    """
    if not verify_webhook_signature(
        raw_body,
        headers,
        secret,
        tolerance_seconds=tolerance_seconds,
        now_seconds=now_seconds,
    ):
        raise NgesendWebhookSignatureError(
            "Invalid or expired ngesend webhook signature"
        )

    body_str = _normalize_raw_body(raw_body)
    if body_str is None:
        raise NgesendWebhookSignatureError(
            "Invalid UTF-8 body in ngesend webhook payload"
        )

    try:
        parsed = json.loads(body_str)
    except json.JSONDecodeError as exc:
        raise NgesendWebhookSignatureError(
            "Invalid JSON body in verified ngesend webhook payload"
        ) from exc

    if not isinstance(parsed, dict):
        raise NgesendWebhookSignatureError(
            "Invalid JSON body in verified ngesend webhook payload"
        )

    return parsed  # type: ignore[return-value]
