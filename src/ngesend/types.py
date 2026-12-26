from __future__ import annotations

from datetime import datetime
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    TypedDict,
    Union,
)

NgesendEnvironment = Union[Literal["LIVE", "TEST"], str]

ApiKeyPermission = Literal["SENDING_ACCESS", "FULL_ACCESS"]

WebhookStatus = Literal["ACTIVE", "DISABLED"]

WebhookEventName = Literal[
    "email.sent",
    "email.delivered",
    "email.bounced",
    "email.complained",
    "email.failed",
]

EmailStatus = Union[
    Literal[
        "QUEUED",
        "SCHEDULED",
        "SENDING",
        "SENT",
        "DELIVERED",
        "BOUNCED",
        "COMPLAINED",
        "FAILED",
        "CANCELLED",
    ],
    str,
]

NgesendErrorName = Literal[
    "validation_error",
    "authentication_error",
    "quota_exhausted",
    "forbidden_error",
    "not_found",
    "idempotency_conflict",
    "unprocessable_entity",
    "rate_limit_exceeded",
    "network_error",
    "timeout_error",
    "internal_server_error",
    "api_error",
]


class _NgesendErrorPayloadRequired(TypedDict):
    name: NgesendErrorName
    message: str
    status_code: int


class NgesendErrorPayload(_NgesendErrorPayloadRequired, total=False):
    retry_after: int


class NgesendSafeResponse(TypedDict):
    data: Optional[Any]
    error: Optional[NgesendErrorPayload]


TransportResponse = Tuple[int, Mapping[str, str], bytes]
TransportCallable = Callable[
    [str, str, Dict[str, str], Optional[bytes], float],
    TransportResponse,
]
AsyncTransportCallable = Callable[
    [str, str, Dict[str, str], Optional[bytes], float],
    Awaitable[TransportResponse],
]


class _EmailAttachmentRequired(TypedDict):
    filename: str
    content: Union[str, bytes, bytearray, memoryview]


class EmailAttachmentInput(_EmailAttachmentRequired, total=False):
    content_type: str
    contentType: str


class _EmailTemplateRefRequired(TypedDict):
    id: str


class EmailTemplateRef(_EmailTemplateRefRequired, total=False):
    variables: Dict[str, str]


SendEmailPayload = TypedDict(
    "SendEmailPayload",
    {
        "from": str,
        "to": Union[str, Sequence[str]],
        "cc": Union[str, Sequence[str]],
        "bcc": Union[str, Sequence[str]],
        "reply_to": Union[str, Sequence[str]],
        "replyTo": Union[str, Sequence[str]],
        "subject": str,
        "html": str,
        "text": str,
        "template_id": str,
        "templateId": str,
        "variables": Dict[str, str],
        "template": EmailTemplateRef,
        "attachments": Sequence[EmailAttachmentInput],
        "scheduled_at": Union[str, datetime],
        "scheduledAt": Union[str, datetime],
    },
    total=False,
)


class _SendEmailResponseRequired(TypedDict):
    id: str
    status: EmailStatus
    environment: NgesendEnvironment
    created_at: str


class SendEmailResponse(_SendEmailResponseRequired, total=False):
    scheduled_at: str


class SendBatchEmailsResponse(TypedDict):
    data: List[SendEmailResponse]


EmailRecord = TypedDict(
    "EmailRecord",
    {
        "id": str,
        "from": str,
        "to": List[str],
        "subject": str,
        "status": EmailStatus,
        "environment": NgesendEnvironment,
        "ses_message_id": str,
        "html_body": str,
        "last_error": str,
        "scheduled_at": str,
        "sent_at": str,
        "delivered_at": str,
        "created_at": str,
    },
    total=False,
)


class ListEmailsResponse(TypedDict):
    data: List[EmailRecord]


class UpdateEmailPayload(TypedDict, total=False):
    scheduled_at: Union[str, datetime]
    scheduledAt: Union[str, datetime]


class DomainRecord(TypedDict):
    id: str
    domain_name: str
    region: str
    mail_from_subdomain: str
    dkim_selector: str
    dkim_public_key: str
    dkim_tokens: List[str]
    dkim_status: str
    mail_from_status: str
    verified_for_sending: bool
    created_at: str


class ListDomainsResponse(TypedDict):
    data: List[DomainRecord]


class CreateDomainPayload(TypedDict, total=False):
    domain_name: str
    domainName: str
    name: str
    region: str


class DeleteResourceResponse(TypedDict):
    id: str
    deleted: bool


class _ApiKeySummaryRequired(TypedDict):
    id: str
    name: str
    key_prefix: str
    environment: NgesendEnvironment
    permission: ApiKeyPermission
    created_at: str
    last_used_at: Optional[str]


class ApiKeySummary(_ApiKeySummaryRequired, total=False):
    domain_id: Optional[str]
    domain_name: Optional[str]
    quota_id: Optional[str]
    quota_name: Optional[str]


class ListApiKeysResponse(TypedDict):
    data: List[ApiKeySummary]


class _CreateApiKeyRequired(TypedDict):
    name: str


class CreateApiKeyPayload(_CreateApiKeyRequired, total=False):
    permission: ApiKeyPermission
    environment: Literal["LIVE", "TEST"]
    domain_id: str
    domainId: str
    quota_id: str
    quotaId: str


class CreateApiKeyResponse(TypedDict):
    id: str
    token: str
    secret: str
    api_key: ApiKeySummary


class WebhookRecord(TypedDict):
    id: str
    url: str
    events: List[WebhookEventName]
    status: WebhookStatus
    secret_prefix: str
    consecutive_failures: int
    created_at: str


class ListWebhooksResponse(TypedDict):
    data: List[WebhookRecord]


class CreateWebhookPayload(TypedDict):
    url: str
    events: Sequence[WebhookEventName]


class CreateWebhookResponse(TypedDict):
    id: str
    signing_secret: str
    secret: str
    webhook: WebhookRecord


class UpdateWebhookPayload(TypedDict):
    status: WebhookStatus


class TemplateRecord(TypedDict):
    id: str
    workspace_id: str
    name: str
    subject: str
    html_body: str
    text_body: str
    created_at: str
    updated_at: str


class ListTemplatesResponse(TypedDict):
    data: List[TemplateRecord]


class _UpsertTemplateRequired(TypedDict):
    name: str
    subject: str


class UpsertTemplatePayload(_UpsertTemplateRequired, total=False):
    html: str
    text: str
    html_body: str
    text_body: str
    htmlBody: str
    textBody: str


WebhookEventData = TypedDict(
    "WebhookEventData",
    {
        "email_id": str,
        "from": str,
        "to": List[str],
        "subject": str,
        "status": EmailStatus,
        "health_score": int,
        "reason": str,
    },
    total=False,
)


class WebhookEventPayload(TypedDict):
    type: Union[WebhookEventName, str]
    created_at: str
    data: WebhookEventData


HeaderBag = Union[
    Mapping[str, Any],
    Sequence[Tuple[str, str]],
]
