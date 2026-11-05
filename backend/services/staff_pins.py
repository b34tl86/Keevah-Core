"""Dial-out PINs: set, removed and checked. A PIN is never logged, stored only as a bcrypt hash, and never sent to the
telephony service: it sends the digits the caller keyed in, and this checks them.

Five wrong PINs within an hour lock the person's dial-out for an hour; the telephony service also stops a call after
two wrong tries, so one call can't work through many guesses.
"""
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.models import StaffPin, Tenant
from backend.services.auth_service import hash_password, verify_password

PIN_LENGTHS = range(4, 7)
FAILURES_TO_LOCK = 5
WINDOW = timedelta(hours=1)
LOCKED_FOR = timedelta(hours=1)
BAD_FORMAT = "Use 4 to 6 digits."
TOO_EASY = "Choose a PIN that's harder to guess."


def pin_problem(pin: str) -> str | None:
    """Why `pin` can't be used, or None. Refuses one digit repeated and straight runs (1234, 654321)."""
    if not (pin.isascii() and pin.isdigit() and len(pin) in PIN_LENGTHS):
        return BAD_FORMAT
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:], strict=False)}
    if steps in ({0}, {1}, {-1}):
        return TOO_EASY
    return None


def staff_names(tenant: Tenant) -> set[str]:
    return {person["name"] for person in tenant.staff_directory or []}


def names_with_pin(db: Session, tenant_id: int) -> list[str]:
    return sorted(db.scalars(select(StaffPin.name).where(StaffPin.tenant_id == tenant_id)))


def set_pin(db: Session, tenant: Tenant, name: str, pin: str) -> None:
    """Set or replace; a new PIN clears any wrong tries and lock. The caller has checked pin_problem and the name."""
    row = db.scalar(select(StaffPin).where(StaffPin.tenant_id == tenant.id, StaffPin.name == name))
    if row is None:
        row = StaffPin(tenant_id=tenant.id, name=name, pin_hash="")
        db.add(row)
    row.pin_hash = hash_password(pin)
    row.failures, row.window_started_at, row.locked_until = 0, None, None


def remove_pin(db: Session, tenant_id: int, name: str) -> bool:
    return bool(db.execute(delete(StaffPin).where(StaffPin.tenant_id == tenant_id, StaffPin.name == name)).rowcount)


def prune(db: Session, tenant: Tenant) -> list[str]:
    """Remove the PINs of people no longer on the staff list (removed or renamed). Returns their names."""
    keep = staff_names(tenant)
    gone = [row for row in db.scalars(select(StaffPin).where(StaffPin.tenant_id == tenant.id)) if row.name not in keep]
    for row in gone:
        db.delete(row)
    return [row.name for row in gone]


def verify(db: Session, tenant_id: int, name: str, pin: str, now: datetime) -> str:
    """"ok", "no_pin", "locked" or "wrong_pin". A wrong PIN counts towards the lock; "locked" is returned for the
    try that locks it too. The caller commits."""
    row = db.scalar(select(StaffPin).where(StaffPin.tenant_id == tenant_id, StaffPin.name == name))
    if row is None:
        return "no_pin"
    if row.locked_until and row.locked_until > now:
        return "locked"
    if row.window_started_at is None or now - row.window_started_at > WINDOW:
        row.failures, row.window_started_at = 0, now
    if pin.isascii() and pin.isdigit() and verify_password(pin, row.pin_hash):
        row.failures, row.window_started_at, row.locked_until = 0, None, None
        return "ok"
    row.failures += 1
    if row.failures >= FAILURES_TO_LOCK:
        row.locked_until = now + LOCKED_FOR
        row.failures, row.window_started_at = 0, None
        return "locked"
    return "wrong_pin"
