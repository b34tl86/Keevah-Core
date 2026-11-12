"""Webhooks (#40): call events sent to other systems as signed POST requests.

How it works:
- Code that records something calls `emit(db, tenant_id, event, payload)`. It adds one outbox row (WebhookDelivery)
  for each of the organisation's switched-on webhooks that asked for the event, in the caller's transaction: the
  caller commits. Nothing is sent from the request.
- The delivery job (`jobs()`, run by the scheduler, so only in the process that holds its lock) sends what is due,
  one request at a time with a timeout, and retries a failure with growing gaps for about a day.
- A webhook whose attempts have failed many times in a row, for more than a day, is switched off, and the
  organisation's owners are emailed.

Every request is signed: `Keevah-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<body>" with the secret>`
(docs/api.md shows how to check it). Requests never go to private, loopback or link-local addresses: the address is
resolved and checked at send time, the request goes to the checked address, and redirects are never followed.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import random
import secrets
import socket
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import (
    CallLog,
    Disposition,
    Membership,
    Tenant,
    User,
    Webhook,
    WebhookDelivery,
)

log = logging.getLogger(__name__)

# The appointment events come from calendar booking (#39): backend/services/calendar/booking.py emits them with each
# booking change, in the same commit.
EVENTS = ("call.started", "call.ended", "message.taken", "call.transferred", "appointment.booked",
          "appointment.rescheduled", "appointment.cancelled")
TEST_EVENT = "webhook.test"  # Send test: only ever to the one webhook

MAX_WEBHOOKS = 10
TIMEOUT_SECONDS = 10.0
CONNECT_SECONDS = 5.0
# The gap before each retry; after the last one the delivery has failed. About 24 hours from the first attempt.
BACKOFF = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10), timedelta(minutes=30),
           timedelta(hours=1), timedelta(hours=2), timedelta(hours=4), timedelta(hours=8), timedelta(hours=8))
MAX_ATTEMPTS = len(BACKOFF) + 1
# Switched off once this many attempts in a row have failed and the first of them was this long ago.
DISABLE_AFTER_FAILURES = 50
DISABLE_AFTER = timedelta(hours=24)
BATCH = 50  # deliveries sent per run of the job
HISTORY_KEPT = 12  # attempts remembered on each delivery
LOG_KEPT_FOR = timedelta(days=30)  # delivered and failed deliveries are deleted after this
SIGNATURE_HEADER = "Keevah-Signature"
USER_AGENT = "Keevah-Webhooks/1"

# Seams for the tests: how a name is resolved, and the transport requests go through.
_resolve: Callable[..., list] = socket.getaddrinfo
_transport: httpx.BaseTransport | None = None


class Blocked(Exception):
    """The address can't be sent to: the message says why, in words for the dashboard."""


# ------------------------------------------------------------------ addresses


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def _private_ok() -> bool:
    return bool(settings.webhooks_allow_private_targets)


def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def url_problem(url: str) -> str | None:
    """Why this address can't be saved, or None. Names that resolve to private addresses are caught at send time."""
    url = url.strip()
    if len(url) > 2000:
        return "Use an address of up to 2,000 characters."
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "Enter a full web address, like https://example.com/hooks/keevah."
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return "Enter a full web address, like https://example.com/hooks/keevah."
    if parts.scheme == "http" and settings.is_production:
        return "Use an https:// address, so call details are encrypted on the way."
    if parts.username or parts.password:
        return "Leave the user name and password out of the address."
    if parts.fragment:
        return "Leave the # part out of the address."
    if port == 0:
        return "Use a real port number."
    host = parts.hostname.rstrip(".").lower()
    if _private_ok():
        return None
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return "Webhooks can't go to this computer or a private network."
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    return "Webhooks can't go to this computer or a private network." if _blocked_ip(ip) else None


def _addresses(host: str, port: int) -> list[str]:
    """The address to send to, checked: every address the name resolves to must be public (unless allowed)."""
    try:
        infos = _resolve(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Blocked("The address's name couldn't be found (DNS)") from None
    found = list(dict.fromkeys(info[4][0] for info in infos))
    if not found:
        raise Blocked("The address's name couldn't be found (DNS)")
    if not _private_ok():
        for raw in found:
            if _blocked_ip(ipaddress.ip_address(raw.split("%")[0])):
                raise Blocked("The address points to a private network, so nothing was sent")
    return found


# ------------------------------------------------------------------ signing


def sign(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def signature_header(secret: str, timestamp: int, body: bytes) -> str:
    return f"t={timestamp},v1={sign(secret, timestamp, body)}"


def body_of(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


# ------------------------------------------------------------------ events


def _iso(value: datetime | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(microsecond=0).isoformat() + ("Z" if value.tzinfo is None else "")
    return value.isoformat()


def _jsonable(payload: dict) -> dict:
    return json.loads(json.dumps(payload, default=lambda v: _iso(v) if isinstance(v, date) else str(v)))


def emit(db: Session, tenant_id: int, event: str, payload: dict) -> int:
    """Queue `event` for every switched-on webhook of the organisation that asked for it; returns how many.

    `payload` is the event's data: JSON-friendly values (datetimes become ISO 8601 UTC). A "transcript" key is sent
    only to webhooks with Include transcript on. Adds rows to `db`; the caller commits, with the change it describes,
    so an event is queued exactly when what it describes was saved. Sending happens later, in the delivery job."""
    if event not in EVENTS:
        raise ValueError(f"Unknown webhook event {event!r}")
    hooks = [h for h in db.scalars(select(Webhook).where(Webhook.tenant_id == tenant_id, Webhook.is_active.is_(True)))
             if event in (h.events or [])]
    if not hooks:
        return 0
    data = _jsonable(payload)
    event_id = "evt_" + uuid.uuid4().hex
    stamp = _iso(utcnow())
    for hook in hooks:
        sent = dict(data) if hook.include_transcript else {k: v for k, v in data.items() if k != "transcript"}
        db.add(WebhookDelivery(
            tenant_id=tenant_id, webhook_id=hook.id, event=event, event_id=event_id,
            payload={"id": event_id, "event": event, "timestamp": stamp, "organisation_id": tenant_id, "data": sent},
            next_attempt_at=utcnow()))
    return len(hooks)


def queue_test(db: Session, hook: Webhook) -> WebhookDelivery:
    """A sample event for Send test, to this webhook only."""
    event_id = "evt_" + uuid.uuid4().hex
    delivery = WebhookDelivery(
        tenant_id=hook.tenant_id, webhook_id=hook.id, event=TEST_EVENT, event_id=event_id,
        payload={"id": event_id, "event": TEST_EVENT, "timestamp": _iso(utcnow()), "organisation_id": hook.tenant_id,
                 "data": {"message": "This is a test from Keevah. Your webhook works."}},
        next_attempt_at=utcnow())
    db.add(delivery)
    return delivery


def resend(db: Session, delivery: WebhookDelivery) -> WebhookDelivery:
    """The same event again, as a new delivery (same event id, so a receiver can tell it's a repeat)."""
    again = WebhookDelivery(tenant_id=delivery.tenant_id, webhook_id=delivery.webhook_id, event=delivery.event,
                            event_id=delivery.event_id, payload=delivery.payload, next_attempt_at=utcnow())
    db.add(again)
    return again


def call_payload(call: CallLog) -> dict:
    """A stored call as webhook data. The transcript is in it; emit() drops it for webhooks that didn't ask."""
    return {
        "call_id": call.id,
        "call_uuid": call.call_uuid,
        "started_at": _iso(call.started_at),
        "ended_at": _iso(call.ended_at),
        "duration_seconds": call.duration_seconds,
        "caller_number": call.caller_id,
        "caller_name": call.caller_name,
        "caller_company": call.caller_company,
        "reference": call.reference_number,
        "reason": call.intent_detected,
        "outcome": call.disposition.value if isinstance(call.disposition, Disposition) else call.disposition,
        "transferred_to": call.transferred_to_extension,
        "summary": call.ai_summary,
        "action_items": list(call.action_items or []),
        "message": call.voicemail_message,
        "callback_number": call.callback_number,
        "transcript": [{"speaker": getattr(t.speaker, "value", t.speaker), "text": t.text, "at_ms": t.timestamp_ms}
                       for t in call.transcripts],
    }


_PUT_THROUGH = ("put_through", "accepted")


def _transfers(call: CallLog) -> list[dict]:
    return [{k: a.get(k) for k in ("department", "person", "style", "outcome")} for a in call.transfer_attempts or []]


def notify_call_stored(db: Session, call: CallLog) -> None:
    """A finished call was saved: call.ended, and message.taken and call.transferred when they apply. Test calls
    from Setup send nothing. Adds rows; the caller commits."""
    if call.is_test or call.disposition == Disposition.blocked:  # a blocked caller (#35) never reached Keeva
        return
    data = call_payload(call)
    emit(db, call.tenant_id, "call.ended", data)
    if call.disposition == Disposition.voicemail:
        emit(db, call.tenant_id, "message.taken", data)
    transfers = _transfers(call)
    if call.disposition == Disposition.transferred or any(t["outcome"] in _PUT_THROUGH for t in transfers):
        emit(db, call.tenant_id, "call.transferred", {**data, "transfers": transfers})


def notify_call_started(db: Session, tenant_id: int, call_uuid: str, *, started_at: datetime | None,
                        caller_number: str | None, caller_name: str | None) -> None:
    emit(db, tenant_id, "call.started", {"call_uuid": call_uuid, "started_at": _iso(started_at or utcnow()),
                                         "caller_number": caller_number, "caller_name": caller_name})


# ------------------------------------------------------------------ sending


def _post(url: str, body: bytes, headers: dict[str, str]) -> int:
    """Send to the checked address with the original name in Host and TLS (SNI and the certificate check), never
    following a redirect. Returns the status code; raises Blocked or httpx errors."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    address = _addresses(host, port)[0]
    literal = f"[{address}]" if ":" in address else address
    netloc = f"{literal}:{parts.port}" if parts.port else literal
    target = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    host_header = parts.hostname + (f":{parts.port}" if parts.port else "")
    if ":" in (parts.hostname or ""):  # an IPv6 literal goes in brackets in Host too
        host_header = f"[{parts.hostname}]" + (f":{parts.port}" if parts.port else "")
    extensions = {"sni_hostname": host} if parts.scheme == "https" else {}
    timeout = httpx.Timeout(TIMEOUT_SECONDS, connect=CONNECT_SECONDS)
    with httpx.Client(timeout=timeout, follow_redirects=False, transport=_transport, trust_env=False) as client:
        response = client.post(target, content=body, headers={**headers, "Host": host_header}, extensions=extensions)
    return response.status_code


def _short_error(exc: Exception) -> str:
    """A line for the delivery log, in our own words: never the address, the body or anything secret."""
    if isinstance(exc, Blocked):
        return str(exc)[:200]
    if isinstance(exc, httpx.TimeoutException):
        return f"No answer within {int(TIMEOUT_SECONDS)} seconds"
    if isinstance(exc, httpx.ConnectError):
        text = str(exc).lower()
        if "certificate" in text or "ssl" in text or "tls" in text:
            return "The receiver's security certificate wasn't accepted"
        return "Couldn't connect to the receiver"
    if isinstance(exc, httpx.HTTPError):
        return "The request failed on the way"
    return "Something went wrong sending it"


def _attempt(delivery: WebhookDelivery, hook: Webhook) -> tuple[bool, int | None, str | None, int]:
    body = body_of(delivery.payload)
    stamp = int(time.time())
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "Keevah-Event": delivery.event,
        "Keevah-Event-Id": delivery.event_id,
        "Keevah-Delivery": str(delivery.id),
        SIGNATURE_HEADER: signature_header(hook.secret, stamp, body),
    }
    started = time.monotonic()
    code, error = None, None
    try:
        code = _post(hook.url, body, headers)
    except Exception as exc:  # every failure is logged on the delivery and retried
        error = _short_error(exc)
    duration = int((time.monotonic() - started) * 1000)
    if code is not None and not 200 <= code < 300:
        error = (f"The receiver sent a redirect ({code}); redirects aren't followed" if 300 <= code < 400
                 else f"The receiver answered {code}")
    return error is None, code, error, duration


def _record(delivery: WebhookDelivery, hook: Webhook, now: datetime, ok: bool, code: int | None, error: str | None,
            duration: int) -> bool:
    """Updates the delivery and its webhook after an attempt. True when the webhook should now be switched off."""
    delivery.attempts += 1
    delivery.last_status_code, delivery.last_error, delivery.last_duration_ms = code, error, duration
    delivery.history = [*(delivery.history or []), {"at": _iso(now), "status_code": code, "duration_ms": duration,
                                                    "error": error}][-HISTORY_KEPT:]
    if ok:
        delivery.status, delivery.delivered_at, delivery.next_attempt_at = "delivered", now, None
        hook.consecutive_failures, hook.failing_since, hook.last_success_at = 0, None, now
        return False
    if delivery.attempts >= MAX_ATTEMPTS:
        delivery.status, delivery.next_attempt_at = "failed", None
    else:
        gap = BACKOFF[delivery.attempts - 1]
        delivery.next_attempt_at = now + gap * random.uniform(0.9, 1.1)  # spreads retries out
    hook.consecutive_failures = (hook.consecutive_failures or 0) + 1
    hook.failing_since = hook.failing_since or now
    hook.last_failure_at = now
    return hook.consecutive_failures >= DISABLE_AFTER_FAILURES and now - hook.failing_since >= DISABLE_AFTER


SWITCHED_OFF = "Not sent: the webhook is switched off"


def switch_off(db: Session, hook: Webhook, reason: str) -> None:
    """Switch a webhook off for good reason, and stop what it still had to send. The caller commits."""
    from backend.services import audit_service

    hook.is_active = False
    hook.disabled_reason = reason[:200]
    db.flush()
    db.execute(update(WebhookDelivery)
               .where(WebhookDelivery.webhook_id == hook.id, WebhookDelivery.status == "pending")
               .values(status="failed", next_attempt_at=None, last_error=SWITCHED_OFF))
    audit_service.record(db, "webhook.disabled", tenant_id=hook.tenant_id, actor_role="system", outcome="failure",
                         target_type="webhook", target_id=hook.id,
                         details={"webhook": hook.description or f"Webhook {hook.id}", "reason": reason[:200]})


def _tell_owners(db: Session, hook: Webhook) -> None:
    """Email the organisation's owners that a webhook was switched off. Best effort: a failure is only logged."""
    from backend.services import roles, security_mail
    from backend.services.email_service import resolve_smtp_config

    try:
        tenant = db.get(Tenant, hook.tenant_id)
        config = resolve_smtp_config(db, tenant)
        if tenant is None or config is None:
            return
        rows = db.execute(select(Membership, User).join(User, User.id == Membership.user_id).where(
            Membership.tenant_id == tenant.id, Membership.is_active.is_(True), Membership.accepted_at.is_not(None),
            User.is_active.is_(True))).all()
        owners = [u.email for m, u in rows if roles.spec_of(db, m).is_owner]
        name = hook.description or f"Webhook {hook.id}"
        message = (f"Keevah switched off the webhook \"{name}\" for {tenant.name}: its receiver has failed every "
                   "request for more than a day. Call events aren't being sent to it. Fix the receiver, then switch "
                   "the webhook back on in Settings → Webhooks, where you can resend what failed.")
        for email in owners:
            security_mail.send_notice(config, email, "A Keevah webhook was switched off", message)
    except Exception:
        log.exception("Couldn't email the owners about webhook %s", hook.id)


def deliver_due(session_factory, *, now: Callable[[], datetime] = utcnow, limit: int = BATCH) -> int:
    """Send what is due, oldest first; returns how many were attempted. Each result is committed as it comes."""
    with session_factory() as db:
        due = list(db.scalars(select(WebhookDelivery.id)
                              .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now())
                              .order_by(WebhookDelivery.next_attempt_at, WebhookDelivery.id).limit(limit)))
        for delivery_id in due:
            delivery = db.get(WebhookDelivery, delivery_id)
            if delivery is None or delivery.status != "pending":
                continue
            hook = db.get(Webhook, delivery.webhook_id)
            if hook is None or not hook.is_active:
                delivery.status, delivery.next_attempt_at, delivery.last_error = "failed", None, SWITCHED_OFF
                db.commit()
                continue
            ok, code, error, duration = _attempt(delivery, hook)
            off = _record(delivery, hook, now(), ok, code, error, duration)
            if off:
                switch_off(db, hook, "Its receiver failed every request for more than a day")
            db.commit()
            if not ok:
                log.info("Webhook %s: delivery %s attempt %s failed: %s", hook.id, delivery.id, delivery.attempts,
                         error)
            if off:
                log.warning("Webhook %s switched off after %s failed attempts in a row", hook.id,
                            hook.consecutive_failures)
                _tell_owners(db, hook)
        return len(due)


def purge_old(session_factory, *, now: Callable[[], datetime] = utcnow) -> int:
    """Delete delivered and failed deliveries older than LOG_KEPT_FOR: they hold call details."""
    with session_factory() as db:
        gone = db.execute(delete(WebhookDelivery).where(WebhookDelivery.status != "pending",
                                                        WebhookDelivery.created_at < now() - LOG_KEPT_FOR)).rowcount
        db.commit()
        return gone


def jobs(session_factory) -> list:
    from backend.services.scheduler import Job

    return [Job("webhooks", lambda: deliver_due(session_factory), every=timedelta(seconds=10)),
            Job("webhook-log-cleanup", lambda: purge_old(session_factory), every=timedelta(hours=6))]
