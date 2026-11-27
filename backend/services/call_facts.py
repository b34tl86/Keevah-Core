"""The facts every report reads off a call: its department, who it was put through to, the wait and after-hours.

Written when the call is saved; calls from before Reports get department, person and after-hours once, at start.
"""
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.models import CallLog, SystemSetting, Tenant
from backend.services import call_tally, caller_numbers
from backend.services.call_tally import reached

BACKFILL_KEY = "call_report_fields_backfilled"
CHUNK = 1000


def call_department(attempts: list[dict], noted: str | None, known: set[str], summary: str | None = None) -> str | None:
    """What the call was about: Keeva's note, else the department of the last attempt that reached someone, else the
    summary's pick. Only the organisation's own departments count; a person with no department names none."""
    if noted in known:
        return noted
    hit = reached(attempts)
    if hit and hit[-1].get("department") in known:
        return hit[-1]["department"]
    if summary in known:
        return summary
    return None


def call_person(attempts: list[dict]) -> str | None:
    """The person on the last attempt that reached someone, by name."""
    hit = reached(attempts)
    return (hit[-1].get("person") or None) if hit else None


def fill_report_fields(call: CallLog, tenant: Tenant, *, noted_department: str | None = None,
                       summary_department: str | None = None, wait_seconds: int | None = None) -> None:
    """Set the five report facts on a call being saved: department, person, wait, after-hours and the caller's number
    in E.164. noted_department is Keeva's own note of the department the call was about, summary_department the call
    summary's pick, and wait_seconds how long the caller waited to be put through (None when not measured)."""
    attempts = call.transfer_attempts or []
    call.department = call_department(attempts, noted_department, set(tenant.department_extensions or {}),
                                      summary_department)
    call.put_through_to = call_person(attempts)
    call.transfer_wait_seconds = wait_seconds
    call.after_hours = call_tally.is_after_hours(tenant, call.started_at)
    call.caller_e164 = caller_numbers.normalise(call.caller_id, tenant.country_code)


def backfill(db: Session) -> int:
    """Fill department, person and after-hours on every stored call, once. Returns how many were filled.

    Wait time stays null: old calls never measured it. Only three columns are read, so no transcript is decrypted.
    """
    if db.get(SystemSetting, BACKFILL_KEY) is not None:
        return 0
    filled = 0
    for tenant in db.scalars(select(Tenant)):
        known = set(tenant.department_extensions or {})
        rows = []
        for call_id, started_at, attempts in db.execute(
                select(CallLog.id, CallLog.started_at, CallLog.transfer_attempts).where(CallLog.tenant_id == tenant.id)):
            attempts = attempts or []
            rows.append({"id": call_id, "department": call_department(attempts, None, known),
                         "put_through_to": call_person(attempts),
                         "after_hours": call_tally.is_after_hours(tenant, started_at)})
        for i in range(0, len(rows), CHUNK):
            db.execute(update(CallLog), rows[i:i + CHUNK])
        filled += len(rows)
    db.add(SystemSetting(key=BACKFILL_KEY, value={"done": True}))
    db.commit()
    return filled
