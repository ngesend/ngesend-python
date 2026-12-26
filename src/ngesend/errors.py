from __future__ import annotations

from typing import Optional

from .types import NgesendErrorName, NgesendErrorPayload


def status_to_error_name(status: int) -> NgesendErrorName:
    if status == 400:
        return "validation_error"
    if status == 401:
        return "authentication_error"
    if status == 402:
        return "quota_exhausted"
    if status == 403:
        return "forbidden_error"
    if status == 404:
        return "not_found"
    if status == 409:
        return "idempotency_conflict"
    if status == 422:
        return "unprocessable_entity"
    if status == 429:
        return "rate_limit_exceeded"
    if status >= 500:
        return "internal_server_error"
    return "api_error"


class NgesendError(Exception):
    """Raised when an ngesend API request fails and ``raise_on_error=True``."""

    name: NgesendErrorName
    code: NgesendErrorName
    message: str
    status_code: int
    retry_after: Optional[int]

    def __init__(self, payload: NgesendErrorPayload) -> None:
        message = payload["message"]
        super().__init__(message)
        self.name = payload["name"]
        self.code = payload["name"]
        self.message = message
        self.status_code = payload["status_code"]
        self.retry_after = payload.get("retry_after")

    def to_dict(self) -> NgesendErrorPayload:
        out: NgesendErrorPayload = {
            "name": self.name,
            "message": self.message,
            "status_code": self.status_code,
        }
        if self.retry_after is not None:
            out["retry_after"] = self.retry_after
        return out

    def __repr__(self) -> str:
        return (
            f"NgesendError(code={self.code!r}, status_code={self.status_code!r}, "
            f"message={self.message!r}, retry_after={self.retry_after!r})"
        )


class NgesendWebhookSignatureError(Exception):
    """Raised when incoming webhook signature verification or JSON parsing fails."""
