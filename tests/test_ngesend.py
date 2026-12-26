from __future__ import annotations

import base64
import hashlib
import hmac
import http.server
import json
import os
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ngesend import (  # noqa: E402
    DEFAULT_BASE_URL,
    SDK_VERSION,
    AsyncNgesend,
    Ngesend,
    NgesendError,
    NgesendWebhookSignatureError,
    construct_webhook_event,
    verify_webhook_signature,
)


class TestNgesendSync(unittest.TestCase):
    def test_missing_api_key_raises_and_env_fallback_works(self) -> None:
        prev_ngesend = os.environ.pop("NGESEND_API_KEY", None)
        prev_resend = os.environ.pop("RESEND_API_KEY", None)
        try:
            with self.assertRaisesRegex(ValueError, "Missing ngesend API key"):
                Ngesend()

            os.environ["RESEND_API_KEY"] = "ns_test_from_resend_env"
            client = Ngesend()
            self.assertEqual(client._api_key, "ns_test_from_resend_env")
            self.assertEqual(client._base_url, DEFAULT_BASE_URL)
        finally:
            os.environ.pop("NGESEND_API_KEY", None)
            os.environ.pop("RESEND_API_KEY", None)
            if prev_ngesend is not None:
                os.environ["NGESEND_API_KEY"] = prev_ngesend
            if prev_resend is not None:
                os.environ["RESEND_API_KEY"] = prev_resend

    def test_emails_send_serializes_options_attachments_datetime_and_headers(self) -> None:
        captured: Dict[str, Any] = {}

        def mock_transport(
            method: str,
            url: str,
            headers: Dict[str, str],
            body: Optional[bytes],
            timeout: float,
        ) -> Tuple[int, Dict[str, str], bytes]:
            captured["method"] = method
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = json.loads(body.decode("utf-8")) if body else None
            captured["timeout"] = timeout
            resp = {
                "id": "8e3b2f4a-1c9d-4e7a-9b21-1234567890ab",
                "status": "QUEUED",
                "environment": "LIVE",
                "created_at": "2026-12-26T04:00:00Z",
            }
            return 202, {"content-type": "application/json"}, json.dumps(resp).encode("utf-8")

        client = Ngesend("ns_live_test_123", transport=mock_transport)
        tz_wib = timezone(timedelta(hours=7))
        schedule_dt = datetime(2026, 12, 27, 16, 0, 0, tzinfo=tz_wib)
        pdf_bytes = b"%PDF-1.7 mock"

        sent = client.emails.send(
            {
                "from": "Acme <no-reply@acme.dev>",
                "to": ["user@example.com"],
                "replyTo": "support@acme.dev",
                "subject": "Invoice #412",
                "templateId": "3c7f8d2a-0000-4000-8000-123456789abc",
                "variables": {"name": "Alex"},
                "scheduled_at": schedule_dt,
                "attachments": [
                    {
                        "filename": "invoice.pdf",
                        "content": pdf_bytes,
                        "contentType": "application/pdf",
                    }
                ],
            },
            idempotency_key="invoice-412",
            timeout=12.5,
        )

        self.assertEqual(sent["id"], "8e3b2f4a-1c9d-4e7a-9b21-1234567890ab")
        self.assertEqual(captured["url"], "https://api.ngesend.dev/v1/emails")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["timeout"], 12.5)
        self.assertEqual(captured["headers"]["Authorization"], "Bearer ns_live_test_123")
        self.assertEqual(captured["headers"]["Idempotency-Key"], "invoice-412")
        self.assertEqual(captured["headers"]["User-Agent"], f"ngesend-python/{SDK_VERSION}")

        body = captured["body"]
        self.assertEqual(body["reply_to"], "support@acme.dev")
        self.assertEqual(body["template_id"], "3c7f8d2a-0000-4000-8000-123456789abc")
        self.assertEqual(body["scheduled_at"], "2026-12-27T09:00:00Z")
        self.assertEqual(
            body["attachments"][0]["content"],
            base64.b64encode(pdf_bytes).decode("ascii"),
        )
        self.assertEqual(body["attachments"][0]["content_type"], "application/pdf")

    def test_emails_send_kwargs_and_batch_and_management_endpoints(self) -> None:
        calls: List[Dict[str, Any]] = []

        def mock_transport(
            method: str,
            url: str,
            headers: Dict[str, str],
            body: Optional[bytes],
            timeout: float,
        ) -> Tuple[int, Dict[str, str], bytes]:
            calls.append(
                {
                    "method": method,
                    "url": url,
                    "headers": headers,
                    "body": json.loads(body.decode("utf-8")) if body else None,
                }
            )
            return 200, {}, json.dumps({"id": "res-1", "deleted": True, "data": []}).encode("utf-8")

        client = Ngesend(
            "ns_live_admin",
            base_url="https://api.ngesend.dev/",
            transport=mock_transport,
        )

        client.emails.send(
            from_="billing@acme.dev",
            to="client@example.com",
            subject="Hello",
            html="<p>Hi</p>",
        )
        client.emails.update(
            "em-1",
            scheduled_at=datetime(2026, 12, 28, 10, 30, 0),
        )
        client.emails.cancel("em-1")
        client.batch.send(
            [
                {
                    "from": "billing@acme.dev",
                    "to": "client@example.com",
                    "subject": "Batch",
                    "text": "Ready",
                }
            ],
            idempotency_key="batch-dec-2026",
        )
        client.domains.create(name="mail.acme.dev", region="ap-southeast-3")
        client.domains.verify("dom-123")
        client.domains.delete("dom-123")
        client.api_keys.create(
            name="Prod App",
            permission="SENDING_ACCESS",
            domain_id="dom-123",
            quota_id="quo-456",
        )
        client.templates.create(
            name="OTP Template",
            subject="Code {{otp}}",
            html="<p>{{otp}}</p>",
            text="{{otp}}",
        )
        client.webhooks.create(
            url="https://acme.dev/hooks/ngesend",
            events=["email.delivered", "email.bounced"],
        )
        client.webhooks.update("wh-1", status="DISABLED")

        self.assertEqual(calls[0]["body"]["from"], "billing@acme.dev")
        self.assertEqual(calls[1]["method"], "PATCH")
        self.assertEqual(calls[1]["body"], {"scheduled_at": "2026-12-28T10:30:00Z"})
        self.assertEqual(calls[2]["url"], "https://api.ngesend.dev/v1/emails/em-1/cancel")
        self.assertEqual(calls[3]["headers"]["Idempotency-Key"], "batch-dec-2026")
        self.assertEqual(len(calls[3]["body"]["emails"]), 1)
        self.assertEqual(
            calls[4]["body"],
            {"domain_name": "mail.acme.dev", "region": "ap-southeast-3"},
        )
        self.assertEqual(calls[5]["url"], "https://api.ngesend.dev/v1/domains/dom-123/verify")
        self.assertEqual(calls[6]["method"], "DELETE")
        self.assertEqual(
            calls[7]["body"],
            {
                "name": "Prod App",
                "permission": "SENDING_ACCESS",
                "domain_id": "dom-123",
                "quota_id": "quo-456",
            },
        )
        self.assertEqual(
            calls[8]["body"],
            {
                "name": "OTP Template",
                "subject": "Code {{otp}}",
                "html_body": "<p>{{otp}}</p>",
                "text_body": "{{otp}}",
            },
        )
        self.assertEqual(
            calls[9]["body"],
            {
                "url": "https://acme.dev/hooks/ngesend",
                "events": ["email.delivered", "email.bounced"],
            },
        )
        self.assertEqual(calls[10]["body"], {"status": "DISABLED"})

        with self.assertRaises(ValueError):
            client.emails.get("   ")

    def test_error_handling_default_raises_and_safe_mode_returns_tuple_dict(self) -> None:
        def rate_limit_transport(
            method: str,
            url: str,
            headers: Dict[str, str],
            body: Optional[bytes],
            timeout: float,
        ) -> Tuple[int, Dict[str, str], bytes]:
            return (
                429,
                {"Retry-After": "45"},
                json.dumps({"message": "Warm-up cap reached"}).encode("utf-8"),
            )

        default_client = Ngesend("ns_live_err", transport=rate_limit_transport)
        with self.assertRaises(NgesendError) as ctx:
            default_client.emails.send(
                from_="a@acme.dev",
                to="b@example.com",
                subject="Hi",
                text="Hi",
            )
        self.assertEqual(ctx.exception.code, "rate_limit_exceeded")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertEqual(ctx.exception.retry_after, 45)
        self.assertEqual(ctx.exception.message, "Warm-up cap reached")

        safe_client = Ngesend(
            "ns_live_err",
            raise_on_error=False,
            transport=rate_limit_transport,
        )
        res = safe_client.emails.send(
            from_="a@acme.dev",
            to="b@example.com",
            subject="Hi",
            text="Hi",
        )
        self.assertIsNone(res["data"])
        self.assertEqual(res["error"]["name"], "rate_limit_exceeded")
        self.assertEqual(res["error"]["status_code"], 429)
        self.assertEqual(res["error"]["retry_after"], 45)

        def timeout_transport(*_args: Any) -> Tuple[int, Dict[str, str], bytes]:
            raise TimeoutError("timed out after 1s")

        timeout_safe = Ngesend(
            "ns_live_timeout",
            raise_on_error=False,
            transport=timeout_transport,
        )
        timeout_res = timeout_safe.emails.list()
        self.assertEqual(timeout_res["error"]["name"], "timeout_error")
        self.assertEqual(timeout_res["error"]["status_code"], 0)

    def test_real_urllib_transport_over_loopback_http_server(self) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                if self.path == "/v1/emails":
                    payload = json.dumps(
                        {
                            "id": "live-http-1",
                            "status": "QUEUED",
                            "environment": "TEST",
                            "created_at": "2026-12-26T04:15:00Z",
                        }
                    ).encode("utf-8")
                    self.send_response(202)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    err = json.dumps({"message": "Insufficient email credits"}).encode("utf-8")
                    self.send_response(402)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    self.wfile.write(err)

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = Ngesend("ns_test_loopback", base_url=f"http://127.0.0.1:{port}")
            queued = client.emails.send(
                from_="test@acme.dev",
                to="dev@example.com",
                subject="Loopback",
                text="OK",
            )
            self.assertEqual(queued["id"], "live-http-1")

            with self.assertRaises(NgesendError) as ctx:
                client.request("POST", "/v1/quota-fail", {})
            self.assertEqual(ctx.exception.code, "quota_exhausted")
            self.assertEqual(ctx.exception.status_code, 402)
            self.assertEqual(ctx.exception.message, "Insufficient email credits")
        finally:
            server.shutdown()
            server.server_close()

    def test_webhook_signature_verification_and_event_construction(self) -> None:
        secrets = [
            "whsec_short_secret_123",
            "whsec_" + ("long_secret_exceeding_64_byte_hmac_block_size_" * 3),
        ]
        payload_obj = {
            "type": "email.bounced",
            "created_at": "2026-12-26T04:10:00Z",
            "data": {
                "email_id": "8e3b2f4a-1c9d-4e7a-9b21-1234567890ab",
                "from": "Acme <no-reply@acme.dev>",
                "to": ["pembeli@contoh.id"],
                "subject": "Konfirmasi Pembayaran #412 ✓ 東京",
                "status": "BOUNCED",
                "health_score": 94,
                "reason": "Permanent: General",
            },
        }
        raw_body = json.dumps(payload_obj, ensure_ascii=False)
        msg_id = "msg_01JNGESENDPYTHON"
        now_seconds = 1798254600
        ts = str(now_seconds - 30)

        client = Ngesend("ns_test_wh")

        for secret in secrets:
            digest = hmac.new(
                secret.encode("utf-8"),
                f"{msg_id}.{ts}.{raw_body}".encode("utf-8"),
                hashlib.sha256,
            ).digest()
            expected_b64 = base64.b64encode(digest).decode("ascii")

            dict_headers = {
                "webhook-id": msg_id,
                "webhook-timestamp": ts,
                "webhook-signature": f"v1,{expected_b64}",
            }
            self.assertTrue(
                verify_webhook_signature(
                    raw_body, dict_headers, secret, now_seconds=now_seconds
                )
            )

            tuple_headers = [
                ("Webhook-Id", msg_id),
                ("Webhook-Timestamp", ts),
                ("Webhook-Signature", f"v1,rotated_old_sig v1,{expected_b64}"),
            ]
            event = client.webhooks.construct_event(
                raw_body.encode("utf-8"),
                tuple_headers,
                secret,
                now_seconds=now_seconds,
            )
            self.assertEqual(event["type"], "email.bounced")
            self.assertEqual(event["data"]["health_score"], 94)

            self.assertFalse(
                verify_webhook_signature(
                    raw_body + " ", dict_headers, secret, now_seconds=now_seconds
                )
            )
            self.assertFalse(
                verify_webhook_signature(
                    raw_body,
                    dict_headers,
                    secret,
                    now_seconds=now_seconds + 301,
                )
            )
            with self.assertRaises(NgesendWebhookSignatureError):
                construct_webhook_event(
                    raw_body,
                    dict_headers,
                    "whsec_wrong",
                    now_seconds=now_seconds,
                )


class TestNgesendAsync(unittest.IsolatedAsyncioTestCase):
    async def test_async_client_send_and_error_handling(self) -> None:
        async def async_mock_transport(
            method: str,
            url: str,
            headers: Dict[str, str],
            body: Optional[bytes],
            timeout: float,
        ) -> Tuple[int, Dict[str, str], bytes]:
            if url.endswith("/v1/emails"):
                return (
                    202,
                    {"content-type": "application/json"},
                    json.dumps(
                        {
                            "id": "async-em-1",
                            "status": "QUEUED",
                            "environment": "LIVE",
                            "created_at": "2026-12-26T04:20:00Z",
                        }
                    ).encode("utf-8"),
                )
            return (
                401,
                {},
                json.dumps({"message": "Invalid API key"}).encode("utf-8"),
            )

        client = AsyncNgesend("ns_live_async", transport=async_mock_transport)
        sent = await client.emails.send(
            from_="Acme <no-reply@acme.dev>",
            to=["user@example.com"],
            subject="Async OTP",
            text="123456",
        )
        self.assertEqual(sent["id"], "async-em-1")

        with self.assertRaises(NgesendError) as ctx:
            await client.domains.list()
        self.assertEqual(ctx.exception.code, "authentication_error")
        self.assertEqual(ctx.exception.status_code, 401)


class TestNgesendSecurityAndValidation(unittest.TestCase):
    def test_rejects_non_http_base_url_schemes(self) -> None:
        for bad_url in ("file:///etc/passwd", "ftp://example.com", "not-a-url"):
            with self.assertRaises(ValueError):
                Ngesend("ns_test_sec", base_url=bad_url)

    def test_strips_lowercase_authorization_override_headers(self) -> None:
        captured_headers: Dict[str, str] = {}

        def mock_transport(
            method: str,
            url: str,
            headers: Dict[str, str],
            body: Optional[bytes],
            timeout: float,
        ) -> Tuple[int, Dict[str, str], bytes]:
            captured_headers.update(headers)
            return 200, {}, b"{}"

        client = Ngesend(
            "ns_live_real_key",
            headers={"authorization": "Bearer leaked-override"},
            transport=mock_transport,
        )
        client.emails.list(headers={"AUTHORIZATION": "Bearer another-override"})
        auth_keys = [k for k in captured_headers if k.lower() == "authorization"]
        self.assertEqual(auth_keys, ["Authorization"])
        self.assertEqual(captured_headers["Authorization"], "Bearer ns_live_real_key")

    def test_validation_guards_empty_sender_recipient_scheduled_at_and_negative_retry(self) -> None:
        def neg_retry_transport(*_args: Any) -> Tuple[int, Dict[str, str], bytes]:
            return 429, {"Retry-After": "-5"}, json.dumps({"message": "limited"}).encode("utf-8")

        client = Ngesend("ns_test_val", raise_on_error=False, transport=neg_retry_transport)

        with self.assertRaises(ValueError):
            client.emails.send(from_="", to="a@example.com", subject="Hi", text="Hi")
        with self.assertRaises(ValueError):
            client.emails.send(from_="a@acme.dev", to="   ", subject="Hi", text="Hi")
        with self.assertRaises(ValueError):
            client.emails.update("em-1")

        res = client.emails.list()
        self.assertEqual(res["error"]["status_code"], 429)
        self.assertNotIn("retry_after", res["error"])

    def test_webhook_rejects_unicode_digits_in_timestamp(self) -> None:
        for bad_ts in ("²", "١٢٣٤٥"):
            headers = {
                "webhook-id": "msg_unicode",
                "webhook-timestamp": bad_ts,
                "webhook-signature": "v1,AAAA",
            }
            self.assertFalse(verify_webhook_signature("{}", headers, "whsec_secret"))


if __name__ == "__main__":
    unittest.main()
