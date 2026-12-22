"""Adapter for Starr's SOAP core: sessions, bounded retries and idempotent writes."""

import base64
import hashlib
import html
import random
import re
import threading
import time
from typing import Any

import httpx

from ..config import get_settings

SESSION_SECONDS = 270  # renew before the core's own expiry
SESSION_CALLS = 20
MAX_ATTEMPTS = 4


class CoreError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(f"{code}: {message}" if message and message != code else code)
        self.code = code
        self.retryable = retryable


def xml_value(xml: str, tag: str) -> str:
    match = re.search(rf"<(?:[\w.-]+:)?{re.escape(tag)}(?:\s[^>]*)?>([\s\S]*?)</(?:[\w.-]+:)?{re.escape(tag)}>", xml, re.IGNORECASE)
    return html.unescape(match.group(1)).strip() if match else ""


def whole_number(value: str) -> int:
    cleaned = re.sub(r"[^\d.]", "", value or "")
    try:
        return round(float(cleaned)) if cleaned else 0
    except ValueError:
        return 0


def read_fault(xml: str, status: int) -> CoreError | None:
    code = xml_value(xml, "faultcode") or xml_value(xml, "Code")
    message = xml_value(xml, "faultstring") or xml_value(xml, "Reason")
    if not code and status < 400 and "<" in xml and not re.search(r"<(?:[\w.-]+:)?Fault[\s>]", xml):
        return None
    known = next(
        (name for name in ("SESSION_EXPIRED", "SYSTEM_BUSY", "POLICY_NOT_FOUND", "CLAIM_NOT_FOUND", "INVALID_REQUEST") if name in xml), ""
    )
    label = known or code or f"HTTP_{status}"
    retryable = known == "SYSTEM_BUSY" or (not known and (status >= 500 or status in {408, 429} or "<" not in xml))
    return CoreError(label, message or f"HTTP {status}", retryable)


class CoreClient:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> None:
        settings = get_settings()
        if not settings.core_configured:
            raise RuntimeError("SOAP core is not configured")
        self.url = settings.core_url.rstrip("/")
        self.username, self.password = settings.core_username, settings.core_password
        self.auth = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        self.http = httpx.Client(timeout=httpx.Timeout(20, connect=10), transport=transport)
        self.sleep = sleep
        self.token, self.expires_at, self.calls = "", 0.0, 0
        self.lock = threading.Lock()

    def envelope(self, operation: str, body: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:core="http://starrhealth.example/core/v1">'
            f"<soap:Body><core:{operation}>{body}</core:{operation}></soap:Body></soap:Envelope>"
        )

    def post(self, operation: str, body: str) -> str:
        """Send one operation with at most MAX_ATTEMPTS tries. Safe for writes because every write carries a RequestId."""
        last: Exception = CoreError("NO_ATTEMPT", operation)
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                self.sleep(min(6.0, 0.6 * 2**attempt) + random.random() * 0.3)
            try:
                response = self.http.post(
                    f"{self.url}/core",
                    headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": operation, "Authorization": f"Basic {self.auth}"},
                    content=self.envelope(operation, body).encode(),
                )
            except httpx.TransportError as error:
                last = CoreError("TRANSPORT", f"{operation} got no answer ({type(error).__name__})", True)
                continue
            fault = read_fault(response.text, response.status_code)
            if fault is None:
                return response.text
            if not fault.retryable:
                raise fault
            last = fault
        raise last

    def session(self, stale: str = "") -> str:
        """Return a live token. `stale` is a token the core just refused; only the first caller to notice logs in again."""
        with self.lock:
            fresh = self.token and time.monotonic() < self.expires_at and self.calls < SESSION_CALLS
            if fresh and self.token != stale:
                self.calls += 1
                return self.token
            xml = self.post(
                "Login",
                f"<core:Username>{html.escape(self.username)}</core:Username><core:Password>{html.escape(self.password)}</core:Password>",
            )
            token = xml_value(xml, "SessionToken")
            if not token:
                raise CoreError("LOGIN_FAILED", "the core did not return a session token")
            self.token, self.calls, self.expires_at = token, 1, time.monotonic() + SESSION_SECONDS
            return token

    def call(self, operation: str, fields: str) -> str:
        token = self.session()
        for renewal in range(3):
            try:
                return self.post(operation, f"<core:SessionToken>{html.escape(token)}</core:SessionToken>{fields}")
            except CoreError as error:
                if error.code != "SESSION_EXPIRED" or renewal == 2:
                    raise
                token = self.session(stale=token)
        raise CoreError("SESSION_EXPIRED", "the session could not be renewed")

    def get_policy(self, policy_number: str) -> dict[str, Any]:
        xml = self.call("GetPolicy", f"<core:PolicyNumber>{html.escape(policy_number)}</core:PolicyNumber>")
        policy = {
            "policyNumber": xml_value(xml, "PolicyNumber") or policy_number,
            "plan": xml_value(xml, "Plan"),
            "memberName": xml_value(xml, "MemberName"),
            "age": whole_number(xml_value(xml, "Age")),
            "gender": xml_value(xml, "Gender"),
            "dateOfBirth": xml_value(xml, "DateOfBirth")[:10],
            "sumInsured": whole_number(xml_value(xml, "SumInsured")),
            "firstPolicyStartDate": xml_value(xml, "FirstPolicyStartDate")[:10],
            "source": "core",
        }
        if not policy["plan"]:
            raise CoreError("POLICY_INCOMPLETE", f"the core returned no plan for {policy_number}")
        return policy

    def submit_decision(self, claim_id: str, decision: str, payable_amount: int, remarks: str, request_id: str) -> dict[str, str]:
        xml = self.call(
            "SubmitClaimDecision",
            f"<core:ClaimId>{html.escape(claim_id)}</core:ClaimId>"
            f"<core:Decision>{html.escape(decision.upper())}</core:Decision>"
            f"<core:PayableAmount>{payable_amount}</core:PayableAmount>"
            f"<core:Remarks>{html.escape(remarks[:1500])}</core:Remarks>"
            f"<core:RequestId>{html.escape(request_id)}</core:RequestId>",
        )
        return {"referenceNumber": xml_value(xml, "ReferenceNumber"), "status": xml_value(xml, "Status"), "raw": xml}

    def get_claim_status(self, claim_id: str) -> dict[str, Any]:
        xml = self.call("GetClaimStatus", f"<core:ClaimId>{html.escape(claim_id)}</core:ClaimId>")
        return {
            "status": xml_value(xml, "Status"),
            "referenceNumber": xml_value(xml, "ReferenceNumber"),
            "payableAmount": whole_number(xml_value(xml, "PayableAmount")),
            "decision": xml_value(xml, "Decision").lower(),
        }


_shared: CoreClient | None = None
_shared_lock = threading.Lock()


def get_core_client() -> CoreClient:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = CoreClient()
        return _shared


def decision_request_id(claim_id: str, decision: str, amount: int, revision: int = 0) -> str:
    """Same decision, same key. Remarks are left out: rewording a note must not create a second payment instruction.

    `revision` counts officer overrides, so going back to an earlier decision is sent as a new instruction.
    """
    digest = hashlib.sha256(f"{claim_id}|{decision}|{amount}|{revision}".encode()).hexdigest()[:24]
    return f"starr-{claim_id}-{digest}"
