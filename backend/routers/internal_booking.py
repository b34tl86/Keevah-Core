"""Booking tools for the telephony service (issue #39): Keeva finds free times, books, moves and cancels appointments
during a call. Loopback only, shared-secret authenticated, like the rest of /internal.

Every answer is 200 with {"ok": bool, ...}: a refusal ("taken", "not_found", "calendar_unavailable"...) carries
`guidance` the AI follows, so the caller always hears something sensible.
"""
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session

from backend.dependencies import get_db
from backend.middleware.rate_limit import limiter
from backend.routers.internal import _active_tenant, verify_internal
from backend.services.calendar import booking
from backend.services.calendar.notify import send_confirmation_job

router = APIRouter(prefix="/internal/appointments/{tenant_id}", dependencies=[Depends(verify_internal)],
                   include_in_schema=False)
Text = Annotated[str, StringConstraints(max_length=200)]


class SlotsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Text | None = None
    day: Text | None = None  # YYYY-MM-DD, local
    time: Text | None = None  # HH:MM, local: closest first
    # Rescheduling: the caller's booking being moved (its day, and time if they have several), found by caller_id.
    caller_id: Text | None = None
    moving_day: Text | None = None
    moving_time: Text | None = None


class BookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_uuid: Annotated[str, StringConstraints(max_length=64)] | None = None
    type: Text | None = None
    start: Text | None = None
    caller_name: Text | None = None
    caller_number: Text | None = None
    caller_email: Annotated[str, StringConstraints(max_length=300)] | None = None
    notes: Annotated[str, StringConstraints(max_length=2000)] | None = None


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_uuid: Annotated[str, StringConstraints(max_length=64)] | None = None
    caller_id: Text | None = None  # the number the call came from
    number: Text | None = None  # a number the caller gave
    name: Text | None = None  # the name it's booked under, needed with `number`
    day: Text | None = None  # the booking's day, local
    time: Text | None = None  # its time, when there's more than one that day
    new_start: Text | None = None  # reschedule only


def _refused(problem: booking.BookingProblem) -> dict:
    return {"ok": False, "reason": problem.reason, "guidance": str(problem), **problem.extra}


def _confirmation(tasks: BackgroundTasks, db: Session, appt, action: str) -> str:
    if appt.caller_email:
        tasks.add_task(send_confirmation_job, appt.tenant_id, appt.id, action, db.get_bind())
        return f"A confirmation email is on its way to {appt.caller_email}; tell the caller."
    return "There's no email address, so make sure the caller has the details: read them back once more."


@router.post("/slots")
@limiter.exempt
async def find_slots(tenant_id: int, body: SlotsIn, request: Request, db: Session = Depends(get_db)):
    tenant = _active_tenant(db, tenant_id)
    try:
        return {"ok": True, **await booking.find_slots(
            db, tenant, body.type, body.day, body.time, caller_id=body.caller_id, moving_day=body.moving_day,
            moving_time=body.moving_time)}
    except booking.BookingProblem as problem:
        return _refused(problem)


@router.post("/book")
@limiter.exempt
async def book(tenant_id: int, body: BookIn, request: Request, tasks: BackgroundTasks,
               db: Session = Depends(get_db)):
    tenant = _active_tenant(db, tenant_id)
    try:
        appt, new = await booking.book(db, tenant, call_uuid=body.call_uuid, type_name=body.type, start=body.start,
                                       caller_name=body.caller_name, caller_number=body.caller_number,
                                       caller_email=body.caller_email, notes=body.notes)
    except booking.BookingProblem as problem:
        return _refused(problem)
    after = _confirmation(tasks, db, appt, "booked") if new else "This booking was already made; don't book it again."
    return {"ok": True, "booked": True, "appointment": booking.appointment_out(appt),
            "guidance": f"Booked. Tell the caller it's booked for {booking.appointment_out(appt)['say']}. {after}"}


@router.post("/reschedule")
@limiter.exempt
async def reschedule(tenant_id: int, body: ChangeIn, request: Request, tasks: BackgroundTasks,
                     db: Session = Depends(get_db)):
    tenant = _active_tenant(db, tenant_id)
    try:
        appt = await booking.reschedule(db, tenant, call_uuid=body.call_uuid, caller_id=body.caller_id,
                                        number=body.number, name=body.name, day=body.day, at=body.time,
                                        new_start=body.new_start)
    except booking.BookingProblem as problem:
        return _refused(problem)
    out = booking.appointment_out(appt)
    return {"ok": True, "rescheduled": True, "appointment": out,
            "guidance": f"Moved. Tell the caller it's now {out['say']}. "
                        + _confirmation(tasks, db, appt, "rescheduled")}


@router.post("/cancel")
@limiter.exempt
async def cancel(tenant_id: int, body: ChangeIn, request: Request, tasks: BackgroundTasks,
                 db: Session = Depends(get_db)):
    tenant = _active_tenant(db, tenant_id)
    try:
        appt = await booking.cancel(db, tenant, call_uuid=body.call_uuid, caller_id=body.caller_id,
                                    number=body.number, name=body.name, day=body.day, at=body.time)
    except booking.BookingProblem as problem:
        return _refused(problem)
    out = booking.appointment_out(appt)
    return {"ok": True, "cancelled": True, "appointment": out,
            "guidance": f"Cancelled. Tell the caller their {out['type']} on {out['say']} is cancelled. "
                        + (_confirmation(tasks, db, appt, "cancelled") if appt.caller_email else "")}
