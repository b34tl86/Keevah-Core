"""Confirmation emails to callers who gave an address: booked, moved or cancelled. Without one, Keeva reads the
details back on the call instead. Sent through the platform's email server, only when it's encrypted."""
import html
import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import Appointment, Tenant
from backend.services import audit_service
from backend.services.calendar import slots
from backend.services.calendar.booking import spoken
from backend.services.email_service import is_encrypted, resolve_smtp_config, send_email_sync

log = logging.getLogger(__name__)
SUBJECTS = {"booked": "Your appointment is booked", "rescheduled": "Your appointment has moved",
            "cancelled": "Your appointment is cancelled"}


def message(tenant: Tenant, appt: Appointment, action: str) -> tuple[str, str, str]:
    """(subject, text, html)."""
    local = appt.start_at.replace(tzinfo=slots.UTC).astimezone(slots.zone(appt.time_zone))
    when = f"{spoken(local)} ({appt.time_zone})"
    name = appt.caller_name or "there"
    lines = {
        "booked": f"Your {appt.type_name} with {tenant.name} is booked for {when}.",
        "rescheduled": f"Your {appt.type_name} with {tenant.name} has moved to {when}.",
        "cancelled": f"Your {appt.type_name} with {tenant.name} on {when} is cancelled.",
    }[action]
    after = ("To change or cancel it, call us and our receptionist will help." if action != "cancelled"
             else "To book again, just call us.")
    text = f"Hello {name},\n\n{lines}\n\n{after}\n\n{tenant.name}\n"
    body = "".join(f"<p>{html.escape(p)}</p>" for p in (f"Hello {name},", lines, after, tenant.name))
    return f"{SUBJECTS[action]}: {tenant.name}", text, f"<!doctype html><html><body>{body}</body></html>"


def send_confirmation_job(tenant_id: int, appointment_id: int, action: str, db_engine: Any = None) -> None:
    """Background task after a booking change. Never raises: the booking stands whether or not the email goes."""
    factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
    with factory() as db:
        appt, tenant = db.get(Appointment, appointment_id), db.get(Tenant, tenant_id)
        if appt is None or tenant is None or appt.tenant_id != tenant_id or not appt.caller_email:
            return
        config = resolve_smtp_config(db, tenant)
        if config is None or not is_encrypted(config):
            why = "no email server" if config is None else "the email server isn't encrypted"
        else:
            subject, text, page = message(tenant, appt, action)
            sent, why = send_email_sync(config, appt.caller_email, subject, text, page)
            if sent:
                return
        log.warning("Appointment %s: confirmation email not sent (%s)", appt.id, why)
        audit_service.record(db, "appointment.email_failed", tenant_id=tenant_id, outcome="failure",
                             target_type="appointment", target_id=appt.id,
                             details={"appointment_id": appt.id, "reason": str(why)[:200]})
        db.commit()
