from __future__ import annotations

import asyncio
import base64
import inspect
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .errors import NgesendError, status_to_error_name
from .types import (
    AsyncTransportCallable,
    CreateApiKeyPayload,
    CreateApiKeyResponse,
    CreateDomainPayload,
    CreateWebhookPayload,
    CreateWebhookResponse,
    DeleteResourceResponse,
    DomainRecord,
    EmailAttachmentInput,
    EmailRecord,
    HeaderBag,
    ListApiKeysResponse,
    ListDomainsResponse,
    ListEmailsResponse,
    ListTemplatesResponse,
    ListWebhooksResponse,
    NgesendErrorPayload,
    SendBatchEmailsResponse,
    SendEmailPayload,
    SendEmailResponse,
    TemplateRecord,
    TransportCallable,
    TransportResponse,
    UpdateEmailPayload,
    UpdateWebhookPayload,
    UpsertTemplatePayload,
    WebhookEventName,
    WebhookEventPayload,
    WebhookRecord,
    WebhookStatus,
)
from .webhooks import (
    DEFAULT_TOLERANCE_SECONDS,
    construct_webhook_event,
    verify_webhook_signature,
)

DEFAULT_BASE_URL = "https://api.ngesend.dev"
SDK_VERSION = "0.1.1"
DEFAULT_TIMEOUT = 30.0


def _validate_base_url(raw_base: str) -> str:
    parsed = urllib.parse.urlsplit(raw_base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "Invalid base_url. Must be an absolute http:// or https:// URL."
        )
    return raw_base.rstrip("/")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


_URLLIB_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _read_env(name: str) -> Optional[str]:
    val = os.environ.get(name)
    if val is not None and val.strip() != "":
        return val.strip()
    return None


def _encode_path_segment(resource_id: str, label: str) -> str:
    trimmed = resource_id.strip() if isinstance(resource_id, str) else ""
    if not trimmed:
        raise ValueError(f"{label} is required")
    return urllib.parse.quote(trimmed, safe="")


def _normalize_datetime(value: Union[str, datetime, None]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            dt = value.replace(tzinfo=timezone.utc)
        else:
            dt = value.astimezone(timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    return value


def _normalize_attachments(
    items: Optional[Sequence[Mapping[str, Any]]],
) -> Optional[List[Dict[str, str]]]:
    if items is None:
        return None
    normalized: List[Dict[str, str]] = []
    for att in items:
        raw_content = att["content"]
        if isinstance(raw_content, str):
            encoded_content = raw_content
        elif isinstance(raw_content, (bytes, bytearray, memoryview)):
            encoded_content = base64.b64encode(bytes(raw_content)).decode("ascii")
        else:
            raise TypeError(
                "Attachment content must be a base64 str or bytes/bytearray"
            )

        entry: Dict[str, str] = {
            "filename": str(att["filename"]),
            "content": encoded_content,
        }
        content_type = att.get("content_type") or att.get("contentType")
        if content_type:
            entry["content_type"] = str(content_type)
        normalized.append(entry)
    return normalized


def _merge_payload(
    payload: Optional[Mapping[str, Any]],
    kwargs: Mapping[str, Any],
) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    if payload is not None:
        merged.update(payload)
    for key, val in kwargs.items():
        if val is not None:
            merged[key] = val
    return merged


def _serialize_send_email_payload(
    payload: Optional[Mapping[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    src = _merge_payload(payload, kwargs)

    sender = src.get("from") if src.get("from") is not None else src.get("from_")
    recipient = src.get("to")
    if sender is None or (isinstance(sender, str) and not sender.strip()):
        raise ValueError("`from` (or `from_`) is required when sending an email")
    if recipient is None or (isinstance(recipient, str) and not recipient.strip()):
        raise ValueError("`to` is required when sending an email")

    reply_to = (
        src.get("reply_to") if src.get("reply_to") is not None else src.get("replyTo")
    )
    template_id = (
        src.get("template_id")
        if src.get("template_id") is not None
        else src.get("templateId")
    )
    raw_scheduled = (
        src.get("scheduled_at")
        if src.get("scheduled_at") is not None
        else src.get("scheduledAt")
    )
    scheduled_at = _normalize_datetime(raw_scheduled)
    attachments = _normalize_attachments(src.get("attachments"))

    out: Dict[str, Any] = {
        "from": sender,
        "to": recipient,
    }
    if src.get("cc") is not None:
        out["cc"] = src["cc"]
    if src.get("bcc") is not None:
        out["bcc"] = src["bcc"]
    if reply_to is not None:
        out["reply_to"] = reply_to
    if src.get("subject") is not None:
        out["subject"] = src["subject"]
    if src.get("html") is not None:
        out["html"] = src["html"]
    if src.get("text") is not None:
        out["text"] = src["text"]
    if template_id is not None:
        out["template_id"] = template_id
    if src.get("variables") is not None:
        out["variables"] = src["variables"]
    if src.get("template") is not None:
        out["template"] = src["template"]
    if attachments is not None:
        out["attachments"] = attachments
    if scheduled_at is not None:
        out["scheduled_at"] = scheduled_at

    return out


def _serialize_domain_create(
    payload: Optional[Mapping[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    src = _merge_payload(payload, kwargs)
    domain_name = (
        src.get("domain_name")
        or src.get("domainName")
        or src.get("name")
        or ""
    )
    out: Dict[str, Any] = {"domain_name": domain_name}
    if src.get("region"):
        out["region"] = src["region"]
    return out


def _serialize_api_key_create(
    payload: Optional[Mapping[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    src = _merge_payload(payload, kwargs)
    domain_id = src.get("domain_id") or src.get("domainId")
    quota_id = src.get("quota_id") or src.get("quotaId")
    out: Dict[str, Any] = {"name": src.get("name", "")}
    if src.get("permission"):
        out["permission"] = src["permission"]
    if src.get("environment"):
        out["environment"] = src["environment"]
    if domain_id:
        out["domain_id"] = domain_id
    if quota_id:
        out["quota_id"] = quota_id
    return out


def _serialize_template_upsert(
    payload: Optional[Mapping[str, Any]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    src = _merge_payload(payload, kwargs)
    html_body = (
        src.get("html_body")
        if src.get("html_body") is not None
        else (
            src.get("htmlBody")
            if src.get("htmlBody") is not None
            else src.get("html", "")
        )
    )
    text_body = (
        src.get("text_body")
        if src.get("text_body") is not None
        else (
            src.get("textBody")
            if src.get("textBody") is not None
            else src.get("text", "")
        )
    )
    return {
        "name": src.get("name", ""),
        "subject": src.get("subject", ""),
        "html_body": html_body,
        "text_body": text_body,
    }


def _urllib_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes],
    timeout: float,
) -> TransportResponse:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "Invalid request URL scheme. Only http:// and https:// are allowed."
        )
    req = urllib.request.Request(url=url, data=body, headers=headers, method=method)
    try:
        with _URLLIB_OPENER.open(req, timeout=timeout) as resp:
            status = int(resp.status)
            resp_headers = {k: v for k, v in resp.headers.items()}
            raw_bytes = resp.read()
            return status, resp_headers, raw_bytes
    except urllib.error.HTTPError as exc:
        try:
            resp_headers = {k: v for k, v in exc.headers.items()} if exc.headers else {}
            raw_bytes = exc.read() if exc.fp is not None else b""
            return int(exc.code), resp_headers, raw_bytes
        finally:
            exc.close()
    except (socket.timeout, TimeoutError) as exc:
        raise TimeoutError(f"Request timed out after {timeout}s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TimeoutError(f"Request timed out after {timeout}s") from exc
        raise ConnectionError(
            f"Network request to ngesend failed: {exc.reason}"
        ) from exc


def _lookup_header_ci(headers: Mapping[str, str], target: str) -> Optional[str]:
    lower = target.lower()
    for key, val in headers.items():
        if key.lower() == lower:
            return val
    return None


class _BaseClient:
    _api_key: str
    _base_url: str
    _default_headers: Dict[str, str]
    _timeout: float
    _raise_on_error: bool

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = DEFAULT_TIMEOUT,
        raise_on_error: bool = True,
    ) -> None:
        resolved_key = (
            (api_key.strip() if isinstance(api_key, str) and api_key.strip() else None)
            or _read_env("NGESEND_API_KEY")
            or _read_env("RESEND_API_KEY")
        )
        if not resolved_key:
            raise ValueError(
                'Missing ngesend API key. Pass `api_key="ns_live_..."` or set the '
                "`NGESEND_API_KEY` environment variable."
            )

        raw_base = (
            (base_url.strip() if isinstance(base_url, str) and base_url.strip() else None)
            or _read_env("NGESEND_BASE_URL")
            or DEFAULT_BASE_URL
        )
        self._api_key = resolved_key
        self._base_url = _validate_base_url(raw_base)
        self._default_headers = dict(headers) if headers else {}
        self._timeout = float(timeout) if timeout and timeout > 0 else DEFAULT_TIMEOUT
        self._raise_on_error = bool(raise_on_error)

    def _prepare_request(
        self,
        path: str,
        body: Optional[Any],
        idempotency_key: Optional[str],
        extra_headers: Optional[Mapping[str, str]],
        timeout: Optional[float],
    ) -> Tuple[str, Dict[str, str], Optional[bytes], float]:
        normalized_path = path if path.startswith("/") else f"/{path}"
        url = f"{self._base_url}{normalized_path}"

        req_headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": f"ngesend-python/{SDK_VERSION}",
        }
        for key, val in self._default_headers.items():
            if key.lower() != "authorization":
                req_headers[key] = val
        if extra_headers:
            for key, val in extra_headers.items():
                if key.lower() != "authorization":
                    req_headers[key] = val
        req_headers["Authorization"] = f"Bearer {self._api_key}"

        if idempotency_key and idempotency_key.strip():
            req_headers["Idempotency-Key"] = idempotency_key.strip()

        encoded_body: Optional[bytes] = None
        if body is not None:
            req_headers["Content-Type"] = "application/json"
            encoded_body = json.dumps(body).encode("utf-8")

        effective_timeout = (
            float(timeout) if timeout is not None and timeout > 0 else self._timeout
        )
        return url, req_headers, encoded_body, effective_timeout

    def _handle_response(
        self,
        status: int,
        resp_headers: Mapping[str, str],
        raw_bytes: bytes,
    ) -> Any:
        raw_text = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else ""
        parsed: Any = None
        if raw_text:
            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed = None

        if status < 200 or status >= 300:
            retry_header = _lookup_header_ci(resp_headers, "retry-after")
            retry_after: Optional[int] = None
            if retry_header is not None:
                try:
                    parsed_retry = int(retry_header.strip())
                    if parsed_retry >= 0:
                        retry_after = parsed_retry
                except ValueError:
                    retry_after = None

            message = f"Request failed with status {status}"
            if isinstance(parsed, dict) and isinstance(parsed.get("message"), str):
                message = parsed["message"]
            elif raw_text.strip():
                message = raw_text.strip()

            err_payload: NgesendErrorPayload = {
                "name": status_to_error_name(status),
                "message": message,
                "status_code": status,
            }
            if retry_after is not None:
                err_payload["retry_after"] = retry_after

            if self._raise_on_error:
                raise NgesendError(err_payload)
            return {"data": None, "error": err_payload}

        result_data = parsed if parsed is not None else {}
        if self._raise_on_error:
            return result_data
        return {"data": result_data, "error": None}

    def _handle_transport_exception(self, exc: BaseException) -> Any:
        if isinstance(exc, NgesendError):
            raise exc
        is_timeout = isinstance(exc, (TimeoutError, socket.timeout))
        err_payload: NgesendErrorPayload = {
            "name": "timeout_error" if is_timeout else "network_error",
            "message": str(exc) or "Network request to ngesend failed",
            "status_code": 0,
        }
        if self._raise_on_error:
            raise NgesendError(err_payload) from exc
        return {"data": None, "error": err_payload}


class Ngesend(_BaseClient):
    """Synchronous ngesend API client."""

    emails: EmailsResource
    batch: BatchResource
    domains: DomainsResource
    api_keys: ApiKeysResource
    webhooks: WebhooksResource
    templates: TemplatesResource

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = DEFAULT_TIMEOUT,
        raise_on_error: bool = True,
        transport: Optional[TransportCallable] = None,
    ) -> None:
        super().__init__(
            api_key,
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            raise_on_error=raise_on_error,
        )
        self._transport: TransportCallable = transport or _urllib_transport
        self.emails = EmailsResource(self)
        self.batch = BatchResource(self)
        self.domains = DomainsResource(self)
        self.api_keys = ApiKeysResource(self)
        self.webhooks = WebhooksResource(self)
        self.templates = TemplatesResource(self)

    @property
    def apiKeys(self) -> ApiKeysResource:
        return self.api_keys

    def request(
        self,
        method: str,
        path: str,
        body: Optional[Any] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        url, req_headers, encoded_body, effective_timeout = self._prepare_request(
            path, body, idempotency_key, headers, timeout
        )
        try:
            status, resp_headers, raw_bytes = self._transport(
                method, url, req_headers, encoded_body, effective_timeout
            )
            return self._handle_response(status, resp_headers, raw_bytes)
        except Exception as exc:
            return self._handle_transport_exception(exc)


class AsyncNgesend(_BaseClient):
    """Asynchronous ngesend API client (zero-dependency via ``asyncio.to_thread``)."""

    emails: AsyncEmailsResource
    batch: AsyncBatchResource
    domains: AsyncDomainsResource
    api_keys: AsyncApiKeysResource
    webhooks: AsyncWebhooksResource
    templates: AsyncTemplatesResource

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: float = DEFAULT_TIMEOUT,
        raise_on_error: bool = True,
        transport: Optional[Union[AsyncTransportCallable, TransportCallable]] = None,
    ) -> None:
        super().__init__(
            api_key,
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            raise_on_error=raise_on_error,
        )
        self._transport = transport
        self.emails = AsyncEmailsResource(self)
        self.batch = AsyncBatchResource(self)
        self.domains = AsyncDomainsResource(self)
        self.api_keys = AsyncApiKeysResource(self)
        self.webhooks = AsyncWebhooksResource(self)
        self.templates = AsyncTemplatesResource(self)

    @property
    def apiKeys(self) -> AsyncApiKeysResource:
        return self.api_keys

    async def request(
        self,
        method: str,
        path: str,
        body: Optional[Any] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        url, req_headers, encoded_body, effective_timeout = self._prepare_request(
            path, body, idempotency_key, headers, timeout
        )
        try:
            if self._transport is None:
                status, resp_headers, raw_bytes = await asyncio.to_thread(
                    _urllib_transport,
                    method,
                    url,
                    req_headers,
                    encoded_body,
                    effective_timeout,
                )
            elif inspect.iscoroutinefunction(self._transport):
                status, resp_headers, raw_bytes = await self._transport(
                    method, url, req_headers, encoded_body, effective_timeout
                )
            else:
                sync_fn: TransportCallable = self._transport  # type: ignore[assignment]
                status, resp_headers, raw_bytes = await asyncio.to_thread(
                    sync_fn,
                    method,
                    url,
                    req_headers,
                    encoded_body,
                    effective_timeout,
                )
            return self._handle_response(status, resp_headers, raw_bytes)
        except Exception as exc:
            return self._handle_transport_exception(exc)


class EmailsResource:
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def send(
        self,
        payload: Optional[SendEmailPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> SendEmailResponse:
        body = _serialize_send_email_payload(payload, **kwargs)
        return self._client.request(
            "POST",
            "/v1/emails",
            body,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def get(
        self,
        email_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        return self._client.request(
            "GET",
            f"/v1/emails/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListEmailsResponse:
        return self._client.request(
            "GET",
            "/v1/emails",
            headers=headers,
            timeout=timeout,
        )

    def update(
        self,
        email_id: str,
        payload: Optional[UpdateEmailPayload] = None,
        *,
        scheduled_at: Optional[Union[str, datetime]] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        src = _merge_payload(payload, {"scheduled_at": scheduled_at})
        raw_dt = (
            src.get("scheduled_at")
            if src.get("scheduled_at") is not None
            else src.get("scheduledAt")
        )
        normalized_dt = _normalize_datetime(raw_dt)
        if not normalized_dt or (
            isinstance(normalized_dt, str) and not normalized_dt.strip()
        ):
            raise ValueError("`scheduled_at` is required when updating an email")
        return self._client.request(
            "PATCH",
            f"/v1/emails/{safe_id}",
            {"scheduled_at": normalized_dt},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def cancel(
        self,
        email_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        return self._client.request(
            "POST",
            f"/v1/emails/{safe_id}/cancel",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class BatchResource:
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def send(
        self,
        emails: Sequence[SendEmailPayload],
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> SendBatchEmailsResponse:
        serialized = [_serialize_send_email_payload(item) for item in emails]
        return self._client.request(
            "POST",
            "/v1/emails/batch",
            {"emails": serialized},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class DomainsResource:
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def create(
        self,
        payload: Optional[CreateDomainPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> DomainRecord:
        return self._client.request(
            "POST",
            "/v1/domains",
            _serialize_domain_create(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListDomainsResponse:
        return self._client.request(
            "GET",
            "/v1/domains",
            headers=headers,
            timeout=timeout,
        )

    def get(
        self,
        domain_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DomainRecord:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return self._client.request(
            "GET",
            f"/v1/domains/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    def verify(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DomainRecord:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return self._client.request(
            "POST",
            f"/v1/domains/{safe_id}/verify",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def remove(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return self._client.request(
            "DELETE",
            f"/v1/domains/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def delete(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return self.remove(
            domain_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class ApiKeysResource:
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def create(
        self,
        payload: Optional[CreateApiKeyPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> CreateApiKeyResponse:
        return self._client.request(
            "POST",
            "/v1/api-keys",
            _serialize_api_key_create(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListApiKeysResponse:
        return self._client.request(
            "GET",
            "/v1/api-keys",
            headers=headers,
            timeout=timeout,
        )

    def remove(
        self,
        api_key_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(api_key_id, "API key ID")
        return self._client.request(
            "DELETE",
            f"/v1/api-keys/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def delete(
        self,
        api_key_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return self.remove(
            api_key_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class _WebhookVerificationMixin:
    def verify(
        self,
        raw_body: Union[str, bytes, bytearray, memoryview],
        headers: HeaderBag,
        secret: str,
        *,
        tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
        now_seconds: Optional[int] = None,
    ) -> bool:
        return verify_webhook_signature(
            raw_body,
            headers,
            secret,
            tolerance_seconds=tolerance_seconds,
            now_seconds=now_seconds,
        )

    def construct_event(
        self,
        raw_body: Union[str, bytes, bytearray, memoryview],
        headers: HeaderBag,
        secret: str,
        *,
        tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
        now_seconds: Optional[int] = None,
    ) -> WebhookEventPayload:
        return construct_webhook_event(
            raw_body,
            headers,
            secret,
            tolerance_seconds=tolerance_seconds,
            now_seconds=now_seconds,
        )


class WebhooksResource(_WebhookVerificationMixin):
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def create(
        self,
        payload: Optional[CreateWebhookPayload] = None,
        *,
        url: Optional[str] = None,
        events: Optional[Sequence[WebhookEventName]] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> CreateWebhookResponse:
        src = _merge_payload(payload, {"url": url, "events": events})
        return self._client.request(
            "POST",
            "/v1/webhooks",
            {"url": src.get("url", ""), "events": list(src.get("events") or [])},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListWebhooksResponse:
        return self._client.request(
            "GET",
            "/v1/webhooks",
            headers=headers,
            timeout=timeout,
        )

    def get(
        self,
        webhook_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> WebhookRecord:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        return self._client.request(
            "GET",
            f"/v1/webhooks/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    def update(
        self,
        webhook_id: str,
        payload: Optional[UpdateWebhookPayload] = None,
        *,
        status: Optional[WebhookStatus] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> WebhookRecord:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        src = _merge_payload(payload, {"status": status})
        return self._client.request(
            "PATCH",
            f"/v1/webhooks/{safe_id}",
            {"status": src.get("status")},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def remove(
        self,
        webhook_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        return self._client.request(
            "DELETE",
            f"/v1/webhooks/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def delete(
        self,
        webhook_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return self.remove(
            webhook_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class TemplatesResource:
    def __init__(self, client: Ngesend) -> None:
        self._client = client

    def create(
        self,
        payload: Optional[UpsertTemplatePayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> TemplateRecord:
        return self._client.request(
            "POST",
            "/v1/templates",
            _serialize_template_upsert(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListTemplatesResponse:
        return self._client.request(
            "GET",
            "/v1/templates",
            headers=headers,
            timeout=timeout,
        )

    def get(
        self,
        template_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> TemplateRecord:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return self._client.request(
            "GET",
            f"/v1/templates/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    def update(
        self,
        template_id: str,
        payload: Optional[UpsertTemplatePayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> TemplateRecord:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return self._client.request(
            "PATCH",
            f"/v1/templates/{safe_id}",
            _serialize_template_upsert(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def remove(
        self,
        template_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return self._client.request(
            "DELETE",
            f"/v1/templates/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    def delete(
        self,
        template_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return self.remove(
            template_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncEmailsResource:
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def send(
        self,
        payload: Optional[SendEmailPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> SendEmailResponse:
        body = _serialize_send_email_payload(payload, **kwargs)
        return await self._client.request(
            "POST",
            "/v1/emails",
            body,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def get(
        self,
        email_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        return await self._client.request(
            "GET",
            f"/v1/emails/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    async def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListEmailsResponse:
        return await self._client.request(
            "GET",
            "/v1/emails",
            headers=headers,
            timeout=timeout,
        )

    async def update(
        self,
        email_id: str,
        payload: Optional[UpdateEmailPayload] = None,
        *,
        scheduled_at: Optional[Union[str, datetime]] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        src = _merge_payload(payload, {"scheduled_at": scheduled_at})
        raw_dt = (
            src.get("scheduled_at")
            if src.get("scheduled_at") is not None
            else src.get("scheduledAt")
        )
        normalized_dt = _normalize_datetime(raw_dt)
        if not normalized_dt or (
            isinstance(normalized_dt, str) and not normalized_dt.strip()
        ):
            raise ValueError("`scheduled_at` is required when updating an email")
        return await self._client.request(
            "PATCH",
            f"/v1/emails/{safe_id}",
            {"scheduled_at": normalized_dt},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def cancel(
        self,
        email_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> EmailRecord:
        safe_id = _encode_path_segment(email_id, "Email ID")
        return await self._client.request(
            "POST",
            f"/v1/emails/{safe_id}/cancel",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncBatchResource:
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def send(
        self,
        emails: Sequence[SendEmailPayload],
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> SendBatchEmailsResponse:
        serialized = [_serialize_send_email_payload(item) for item in emails]
        return await self._client.request(
            "POST",
            "/v1/emails/batch",
            {"emails": serialized},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncDomainsResource:
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def create(
        self,
        payload: Optional[CreateDomainPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> DomainRecord:
        return await self._client.request(
            "POST",
            "/v1/domains",
            _serialize_domain_create(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListDomainsResponse:
        return await self._client.request(
            "GET",
            "/v1/domains",
            headers=headers,
            timeout=timeout,
        )

    async def get(
        self,
        domain_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DomainRecord:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return await self._client.request(
            "GET",
            f"/v1/domains/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    async def verify(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DomainRecord:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return await self._client.request(
            "POST",
            f"/v1/domains/{safe_id}/verify",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def remove(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(domain_id, "Domain ID")
        return await self._client.request(
            "DELETE",
            f"/v1/domains/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def delete(
        self,
        domain_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return await self.remove(
            domain_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncApiKeysResource:
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def create(
        self,
        payload: Optional[CreateApiKeyPayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> CreateApiKeyResponse:
        return await self._client.request(
            "POST",
            "/v1/api-keys",
            _serialize_api_key_create(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListApiKeysResponse:
        return await self._client.request(
            "GET",
            "/v1/api-keys",
            headers=headers,
            timeout=timeout,
        )

    async def remove(
        self,
        api_key_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(api_key_id, "API key ID")
        return await self._client.request(
            "DELETE",
            f"/v1/api-keys/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def delete(
        self,
        api_key_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return await self.remove(
            api_key_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncWebhooksResource(_WebhookVerificationMixin):
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def create(
        self,
        payload: Optional[CreateWebhookPayload] = None,
        *,
        url: Optional[str] = None,
        events: Optional[Sequence[WebhookEventName]] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> CreateWebhookResponse:
        src = _merge_payload(payload, {"url": url, "events": events})
        return await self._client.request(
            "POST",
            "/v1/webhooks",
            {"url": src.get("url", ""), "events": list(src.get("events") or [])},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListWebhooksResponse:
        return await self._client.request(
            "GET",
            "/v1/webhooks",
            headers=headers,
            timeout=timeout,
        )

    async def get(
        self,
        webhook_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> WebhookRecord:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        return await self._client.request(
            "GET",
            f"/v1/webhooks/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    async def update(
        self,
        webhook_id: str,
        payload: Optional[UpdateWebhookPayload] = None,
        *,
        status: Optional[WebhookStatus] = None,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> WebhookRecord:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        src = _merge_payload(payload, {"status": status})
        return await self._client.request(
            "PATCH",
            f"/v1/webhooks/{safe_id}",
            {"status": src.get("status")},
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def remove(
        self,
        webhook_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(webhook_id, "Webhook ID")
        return await self._client.request(
            "DELETE",
            f"/v1/webhooks/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def delete(
        self,
        webhook_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return await self.remove(
            webhook_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )


class AsyncTemplatesResource:
    def __init__(self, client: AsyncNgesend) -> None:
        self._client = client

    async def create(
        self,
        payload: Optional[UpsertTemplatePayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> TemplateRecord:
        return await self._client.request(
            "POST",
            "/v1/templates",
            _serialize_template_upsert(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def list(
        self,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> ListTemplatesResponse:
        return await self._client.request(
            "GET",
            "/v1/templates",
            headers=headers,
            timeout=timeout,
        )

    async def get(
        self,
        template_id: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> TemplateRecord:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return await self._client.request(
            "GET",
            f"/v1/templates/{safe_id}",
            headers=headers,
            timeout=timeout,
        )

    async def update(
        self,
        template_id: str,
        payload: Optional[UpsertTemplatePayload] = None,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
        **kwargs: Any,
    ) -> TemplateRecord:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return await self._client.request(
            "PATCH",
            f"/v1/templates/{safe_id}",
            _serialize_template_upsert(payload, **kwargs),
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def remove(
        self,
        template_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        safe_id = _encode_path_segment(template_id, "Template ID")
        return await self._client.request(
            "DELETE",
            f"/v1/templates/{safe_id}",
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )

    async def delete(
        self,
        template_id: str,
        *,
        idempotency_key: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> DeleteResourceResponse:
        return await self.remove(
            template_id,
            idempotency_key=idempotency_key,
            headers=headers,
            timeout=timeout,
        )
