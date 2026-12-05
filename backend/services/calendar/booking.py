"""Finding, booking, moving and cancelling appointments on a call (the telephony service's tools, through /internal).

Never double-booked: each calendar books one appointment at a time (a lock per calendar), and right before an event
is made or moved its time is checked again against the calendar's busy times and the appointments Keevah already
booked into it. Idempotent: a booking is keyed by call, type and start, so a retried request (or the AI asking twice)
finds the booking it already made, and the calendar event's own id (Google) or transactionId (Microsoft) comes from
the same key.

Callers can only move or cancel bookings Keevah made, found by the number they're calling from and the day.
"""
import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import Appointment, CalendarConnection, Tenant
from backend.services import audit_service, webhooks
from backend.services.calendar import connections, providers, slots
from backend.services.calendar.settings import AppointmentSettingsIn, AppointmentType, bookable_types, stored

log = logging.getLogger(__name__)
SEARCH_DAYS = 14  # without a day asked for, the next two weeks are searched
_locks: dict[int, asyncio.Lock] = {}
# Called for each booking change just before it is committed, with (db, appointment, action: "booked" | "rescheduled"
# | "cancelled"): the one place a booking is created, moved or cancelled, for webhooks (issue #40) and the like. What a
# listener adds to the session (an outbox row) is committed with the booking. Best effort: a listener that fails is
# logged and never undoes the booking.
listeners: list[Callable[[Session, Appointment, str], None]] = []


def payload(db: Session, appt: Appointment) -> dict:
    """An appointment as an outside system would want it (e.g. a webhook's `appointment.booked`): times ISO UTC."""
    from backend.models import CallLog

    call_id = db.scalar(select(CallLog.id).where(CallLog.tenant_id == appt.tenant_id,
                                                 CallLog.call_uuid == appt.call_uuid)) if appt.call_uuid else None
    return {"id": appt.id, "status": appt.status, "type": appt.type_name,
            "start": appt.start_at.isoformat(timespec="seconds") + "Z",
            "end": appt.end_at.isoformat(timespec="seconds") + "Z", "time_zone": appt.time_zone,
            "caller_name": appt.caller_name, "caller_number": appt.caller_number, "caller_email": appt.caller_email,
            "call_uuid": appt.call_uuid, "call_id": call_id, "calendar_provider": appt.provider,
            "calendar": appt.calendar_label}


def _changed(db: Session, appt: Appointment, action: str) -> None:
    for listener in listeners:
        try:
            listener(db, appt, action)
        except Exception:
            log.exception("A booking listener failed for appointment %s", appt.id)


def _webhook(db: Session, appt: Appointment, action: str) -> None:
    """appointment.booked, appointment.rescheduled or appointment.cancelled to the organisation's webhooks (#40),
    queued in the same commit as the change."""
    webhooks.emit(db, appt.tenant_id, f"appointment.{action}", payload(db, appt))


listeners.append(_webhook)


class BookingProblem(Exception):
    """Something the AI should tell the caller about; `reason` is a short code, the message its guidance."""

    def __init__(self, reason: str, message: str, **extra) -> None:
        super().__init__(message)
        self.reason, self.extra = reason, extra


@dataclass
class Setup:
    tenant: Tenant
    value: AppointmentSettingsIn
    kind: AppointmentType
    conn: CalendarConnection

    @property
    def rules(self) -> slots.Rules:
        return slots.Rules(self.value.hours, self.tenant.time_zone or "UTC", self.value.days_ahead,
                           self.value.min_notice_minutes, self.value.slot_step_minutes)

    @property
    def shape(self) -> slots.Kind:
        return slots.Kind(self.kind.minutes, self.kind.buffer_before, self.kind.buffer_after)

    @property
    def tz(self):
        return slots.zone(self.tenant.time_zone)


def telephony_config(db: Session, tenant: Tenant) -> dict | None:
    """What a call needs to offer booking; None when the organisation hasn't set it up (no tools offered then)."""
    if not tenant.appointments_enabled:
        return None
    kinds = bookable_types(db, tenant.id)
    if not kinds:
        return None
    return {"types": [{"name": k.name, "minutes": k.minutes} for k in kinds], "time_zone": tenant.time_zone or "UTC"}


def _setup(db: Session, tenant: Tenant, type_name: str | None) -> Setup:
    if not tenant.appointments_enabled:
        raise BookingProblem("off", "Booking isn't available right now. Offer to take a message instead.")
    value = stored(db, tenant.id)
    kinds = bookable_types(db, tenant.id, value)
    if not kinds:
        raise BookingProblem("off", "Booking isn't available right now. Offer to take a message instead.")
    wanted = (type_name or "").strip().casefold()
    kind = next((k for k in kinds if k.name.casefold() == wanted), None)
    if kind is None and len(kinds) == 1 and not wanted:
        kind = kinds[0]
    if kind is None:
        raise BookingProblem("unknown_type", "Ask which kind of appointment they want: "
                             + ", ".join(k.name for k in kinds) + ".", types=[k.name for k in kinds])
    return Setup(tenant, value, kind, connections.find(db, tenant.id, kind.calendar_id))


# ------------------------------------------------------------------ words for the AI

def spoken(local: datetime) -> str:
    hour = local.hour % 12 or 12
    minutes = f":{local.minute:02d}" if local.minute else ""
    return f"{local:%A} {local.day} {local:%B} at {hour}{minutes} {'am' if local.hour < 12 else 'pm'}"


def _slot_out(slot: slots.Slot) -> dict:
    return {"start": slot.local_start.strftime("%Y-%m-%dT%H:%M"), "say": spoken(slot.local_start)}


def _local(moment: datetime, tz) -> datetime:
    return moment.replace(tzinfo=slots.UTC).astimezone(tz)


def appointment_out(appt: Appointment) -> dict:
    tz = slots.zone(appt.time_zone)
    local = _local(appt.start_at, tz)
    return {"type": appt.type_name, "start": local.strftime("%Y-%m-%dT%H:%M"), "say": spoken(local),
            "caller_name": appt.caller_name, "status": appt.status}


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        raise BookingProblem("bad_date", "Ask the caller which day they mean, then try again.") from None


def _parse_clock(value: str | None) -> time | None:
    if not value:
        return None
    match = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?", value)
    if not match or int(match.group(1)) > 23 or int(match.group(2) or 0) > 59:
        return None
    return time(int(match.group(1)), int(match.group(2) or 0))


def _parse_start(value: str | None, tz) -> datetime:
    """A start the AI passes back: local "YYYY-MM-DDTHH:MM" as offered (an offset, if given, is respected)."""
    try:
        moment = datetime.fromisoformat((value or "").strip())
    except ValueError:
        raise BookingProblem("bad_time", "Use one of the start times find_appointment_slots gave.") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment.astimezone(slots.UTC).replace(tzinfo=None, second=0, microsecond=0)


# ------------------------------------------------------------------ busy times

def _keevah_busy(db: Session, conn_id: int, start: datetime, end: datetime, skip: int | None = None) -> slots.Busy:
    rows = db.scalars(select(Appointment).where(
        Appointment.connection_id == conn_id, Appointment.status == "booked",
        Appointment.start_at < end, Appointment.end_at > start))
    return [(a.start_at, a.end_at) for a in rows if a.id != skip]


async def _busy(db: Session, setup: Setup, start: datetime, end: datetime, skip: Appointment | None = None) -> slots.Busy:
    conn = setup.conn
    try:
        found = await connections.call(db, conn, lambda token: providers.busy(
            conn.provider, token, conn.calendar_id, start, end))
    except providers.Revoked:
        raise BookingProblem("calendar_unavailable", "The calendar can't be reached right now. Apologise and offer "
                             "to take a message so the team can book it.") from None
    except providers.CalendarError as exc:
        log.warning("Calendar %s: busy times not read (%s)", conn.id, exc)
        raise BookingProblem("calendar_unavailable", "The calendar can't be reached right now. Apologise and offer "
                             "to take a message so the team can book it.") from None
    if skip is not None:  # the appointment being moved is busy in its own calendar: not in its own way
        found = [b for b in found if b != (skip.start_at, skip.end_at)]
    return found + _keevah_busy(db, conn.id, start, end, skip.id if skip else None)


def _range(setup: Setup, now: datetime, day: date | None) -> tuple[datetime, datetime, slots.Rules]:
    rules = setup.rules
    if day is None:
        rules = slots.Rules(rules.hours, rules.time_zone, min(rules.days_ahead, SEARCH_DAYS), rules.min_notice_minutes,
                            rules.step_minutes)
        first, last = slots.window(rules, now)
    else:
        first = slots._utc(datetime.combine(day, time(0), tzinfo=setup.tz))
        last = slots._utc(datetime.combine(day + timedelta(days=1), time(0), tzinfo=setup.tz))
    pad_before, pad_after = timedelta(minutes=setup.kind.buffer_before), timedelta(minutes=setup.kind.buffer_after)
    return first - pad_before, last + pad_after, rules


async def find_slots(db: Session, tenant: Tenant, type_name: str | None, day: str | None, near: str | None,
                     *, now: datetime | None = None, skip: Appointment | None = None, caller_id: str | None = None,
                     moving_day: str | None = None, moving_time: str | None = None) -> dict:
    """Free times. When rescheduling, moving_day (and moving_time) name the caller's booking being moved: its own
    time doesn't count as busy, so a time overlapping it (say half an hour later) can be offered."""
    now = now or utcnow()
    if skip is None and moving_day:
        moving = find_bookings(db, tenant, caller_id=caller_id, number=None, name=None, day=moving_day,
                               at=moving_time, now=now)
        skip = moving[0] if len(moving) == 1 else None
        if skip is not None and not type_name:
            type_name = skip.type_name
    setup = _setup(db, tenant, type_name)
    wanted = _parse_day(day)
    start, end, rules = _range(setup, now, wanted)
    busy = await _busy(db, setup, start, end, skip)
    found = slots.free_slots(rules, setup.shape, busy, now, on=wanted, near=_parse_clock(near))
    result = {"type": setup.kind.name, "minutes": setup.kind.minutes, "slots": [_slot_out(s) for s in found]}
    if found:
        result["guidance"] = ("Offer two or three of these times in words, using `say`. When the caller picks one, read "
                              "back the type, day, date and time, their name and number, and book only after they "
                              "say yes. Pass `start` exactly as given.")
    elif wanted is not None:
        first, last, soon = _range(setup, now, None)
        later = slots.free_slots(soon, setup.shape, await _busy(db, setup, first, last, skip), now, limit=3)
        result["guidance"] = "Nothing is free that day. Ask which other day suits them" + (
            ", or offer the earliest free times listed in `earliest`." if later else ".")
        if later:
            result["earliest"] = [_slot_out(s) for s in later]
    else:
        result["guidance"] = (f"Nothing is free in the next {rules.days_ahead + 1} days. Apologise and offer to take a "
                              "message so the team can call back to book.")
    return result


# ------------------------------------------------------------------ book, move, cancel

def _clean(value: str | None, limit: int) -> str | None:
    value = " ".join((value or "").split())[:limit]
    return value or None


_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def _event(setup: Setup, appt_name: str | None, number: str | None, notes: str | None, start: datetime,
           end: datetime) -> providers.Event:
    who = appt_name or "a caller"
    lines = [f"Booked by Keevah on a phone call with {who}."]
    if number:
        lines.append(f"Phone: {number}")
    if notes:
        lines.append(f"Notes: {notes}")
    return providers.Event(f"{setup.kind.name}: {who}", "\n".join(lines), start, end, setup.tenant.time_zone or "UTC")


def _lock(conn_id: int) -> asyncio.Lock:
    return _locks.setdefault(conn_id, asyncio.Lock())


async def _check_free(db: Session, setup: Setup, start: datetime, now: datetime,
                      skip: Appointment | None = None) -> datetime:
    """The end of an appointment at `start`, once it's sure the time can be booked: raises "taken" otherwise, with
    the closest free times that day."""
    if not slots.is_bookable(setup.rules, setup.shape, start, now):
        raise BookingProblem("not_bookable", "That time can't be booked. Use find_appointment_slots and offer one of "
                             "the times it gives.")
    end = start + timedelta(minutes=setup.kind.minutes)
    before, after = timedelta(minutes=setup.kind.buffer_before), timedelta(minutes=setup.kind.buffer_after)
    busy = await _busy(db, setup, start - before, end + after, skip)
    if slots.overlaps(start - before, end + after, busy):
        local = _local(start, setup.tz)
        day_start, day_end, rules = _range(setup, now, local.date())
        others = slots.free_slots(rules, setup.shape, await _busy(db, setup, day_start, day_end, skip), now,
                                  on=local.date(), near=local.time(), limit=3)
        raise BookingProblem("taken", "That time has just been taken. Apologise and offer one of `alternatives`, or "
                             "ask about another day.", alternatives=[_slot_out(s) for s in others])
    return end


def _history(appt: Appointment, action: str, call_uuid: str | None, **extra) -> None:
    appt.history = [*(appt.history or []), {"action": action, "at": utcnow().isoformat(timespec="seconds"),
                                            "call_uuid": call_uuid, **extra}]


def _audit(db: Session, appt: Appointment, action: str, call_uuid: str | None) -> None:
    audit_service.record(db, f"appointment.{action}", tenant_id=appt.tenant_id,
                         target_type="appointment", target_id=appt.id,
                         details={"appointment_id": appt.id, "type": appt.type_name,
                                  "start": appt.start_at.isoformat(timespec="minutes"),
                                  "caller_name": appt.caller_name, "call_uuid": call_uuid})


async def book(db: Session, tenant: Tenant, *, call_uuid: str | None, type_name: str | None, start: str | None,
               caller_name: str | None, caller_number: str | None, caller_email: str | None, notes: str | None,
               now: datetime | None = None) -> tuple[Appointment, bool]:
    """Books the appointment; returns it and whether it's new (False: this request was already done)."""
    now = now or utcnow()
    setup = _setup(db, tenant, type_name)
    begins = _parse_start(start, setup.tz)
    name, number = _clean(caller_name, 200), _clean(caller_number, 64)
    if not name:
        raise BookingProblem("need_name", "Ask for the caller's name before booking.")
    email = _clean(caller_email, 254)
    if email and not _EMAIL.match(email):
        raise BookingProblem("bad_email", "That email address doesn't look right. Read it back to the caller and "
                             "check it, or book without it.")
    note = _clean(notes, 1000)
    key = f"{call_uuid or 'no-call'}:{setup.kind.id}:{begins.isoformat(timespec='minutes')}"
    async with _lock(setup.conn.id):
        done = db.scalar(select(Appointment).where(Appointment.tenant_id == tenant.id, Appointment.booking_key == key))
        if done is not None:
            return done, False
        end = await _check_free(db, setup, begins, now)
        conn = setup.conn
        event = _event(setup, name, number, note, begins, end)
        try:
            event_id = await connections.call(db, conn, lambda token: providers.create_event(
                conn.provider, token, conn.calendar_id, event, key))
        except providers.CalendarError as exc:
            log.warning("Calendar %s: event not made (%s)", conn.id, exc)
            raise BookingProblem("calendar_unavailable", "The booking didn't go through: the calendar can't be "
                                 "reached. Apologise and offer to take a message so the team can book it.") from None
        appt = Appointment(tenant_id=tenant.id, connection_id=conn.id, provider=conn.provider,
                           provider_event_id=event_id, calendar_label=connections.label(conn, tenant),
                           type_id=setup.kind.id, type_name=setup.kind.name, start_at=begins, end_at=end,
                           time_zone=tenant.time_zone or "UTC", caller_name=name, caller_number=number,
                           caller_email=email, notes=note, call_uuid=call_uuid, booking_key=key, history=[])
        _history(appt, "booked", call_uuid)
        db.add(appt)
        db.flush()
        _audit(db, appt, "booked", call_uuid)
        _changed(db, appt, "booked")
        db.commit()
    return appt, True


def _digits(number: str | None) -> str:
    return "".join(ch for ch in number or "" if ch.isdigit())[-9:]


def find_bookings(db: Session, tenant: Tenant, *, caller_id: str | None, number: str | None, name: str | None,
                  day: str | None, at: str | None, now: datetime | None = None) -> list[Appointment]:
    """The caller's upcoming bookings Keevah made: by the number they're calling from, or a number they give together
    with the name it was booked under. Narrowed to a day (and a time) when given."""
    now = now or utcnow()
    rows = db.scalars(select(Appointment).where(Appointment.tenant_id == tenant.id, Appointment.status == "booked",
                                                Appointment.start_at >= now).order_by(Appointment.start_at))
    calling, given = _digits(caller_id), _digits(number)
    first = (name or "").split()[0].casefold() if (name or "").split() else ""

    def theirs(appt: Appointment) -> bool:
        booked = _digits(appt.caller_number)
        if not booked:
            return False
        if len(calling) >= 6 and booked == calling:
            return True
        booked_first = (appt.caller_name or "").split()[0].casefold() if (appt.caller_name or "").split() else ""
        return len(given) >= 6 and booked == given and bool(first) and booked_first == first

    found = [a for a in rows if theirs(a)]
    tz = slots.zone(tenant.time_zone)
    wanted = _parse_day(day)
    if wanted is not None:
        found = [a for a in found if _local(a.start_at, tz).date() == wanted]
    clock = _parse_clock(at)
    if clock is not None and len(found) > 1:
        exact = [a for a in found if _local(a.start_at, tz).time().replace(second=0) == clock]
        found = exact or found
    return found


def _one(found: list[Appointment]) -> Appointment:
    if not found:
        raise BookingProblem("not_found", "No booking made by phone matches. Check the day with the caller, and that "
                             "they're calling from the number they booked with (or ask for that number and the name "
                             "it's under). If it still can't be found, offer to take a message.")
    if len(found) > 1:
        raise BookingProblem("which", "There's more than one booking. Ask which one they mean, then try again with "
                             "its time.", bookings=[appointment_out(a) for a in found[:5]])
    return found[0]


def _setup_for(db: Session, tenant: Tenant, appt: Appointment) -> Setup:
    setup = _setup(db, tenant, appt.type_name)
    if setup.conn.id != appt.connection_id:
        conn = db.get(CalendarConnection, appt.connection_id) if appt.connection_id else None
        if conn is None or conn.status != "connected":
            raise BookingProblem("calendar_unavailable", "This booking's calendar can't be reached. Offer to take a "
                                 "message so the team can change it.")
        setup.conn = conn
    return setup


async def reschedule(db: Session, tenant: Tenant, *, call_uuid: str | None, caller_id: str | None, number: str | None,
                     name: str | None, day: str | None, at: str | None, new_start: str | None,
                     now: datetime | None = None) -> Appointment:
    now = now or utcnow()
    appt = _one(find_bookings(db, tenant, caller_id=caller_id, number=number, name=name, day=day, at=at, now=now))
    setup = _setup_for(db, tenant, appt)
    begins = _parse_start(new_start, setup.tz)
    if begins == appt.start_at:
        return appt
    async with _lock(setup.conn.id):
        db.refresh(appt)
        if appt.status != "booked":
            raise BookingProblem("not_found", "That booking was cancelled meanwhile. Offer to book a new one.")
        end = await _check_free(db, setup, begins, now, skip=appt)
        conn = setup.conn
        event = _event(setup, appt.caller_name, appt.caller_number, appt.notes, begins, end)
        try:
            await connections.call(db, conn, lambda token: providers.move_event(
                conn.provider, token, conn.calendar_id, appt.provider_event_id, event))
        except providers.CalendarError as exc:
            log.warning("Calendar %s: event not moved (%s)", conn.id, exc)
            raise BookingProblem("calendar_unavailable", "The booking couldn't be moved: the calendar can't be "
                                 "reached. Apologise and offer to take a message.") from None
        before = appt.start_at
        appt.start_at, appt.end_at = begins, end
        _history(appt, "rescheduled", call_uuid, **{"from": before.isoformat(timespec="minutes")})
        _audit(db, appt, "rescheduled", call_uuid)
        _changed(db, appt, "rescheduled")
        db.commit()
    return appt


async def cancel(db: Session, tenant: Tenant, *, call_uuid: str | None, caller_id: str | None, number: str | None,
                 name: str | None, day: str | None, at: str | None, now: datetime | None = None) -> Appointment:
    if not tenant.appointments_enabled:  # as _setup: a call already under way when the switch went off
        raise BookingProblem("off", "Booking isn't available right now. Offer to take a message instead.")
    appt = _one(find_bookings(db, tenant, caller_id=caller_id, number=number, name=name, day=day, at=at, now=now))
    conn = db.get(CalendarConnection, appt.connection_id) if appt.connection_id else None
    if conn is not None and appt.provider_event_id:
        try:
            await connections.call(db, conn, lambda token: providers.delete_event(
                conn.provider, token, conn.calendar_id, appt.provider_event_id))
        except providers.CalendarError as exc:
            log.warning("Calendar %s: event not deleted (%s)", conn.id, exc)
            raise BookingProblem("calendar_unavailable", "The booking couldn't be cancelled: the calendar can't be "
                                 "reached. Apologise and offer to take a message.") from None
    appt.status = "cancelled"
    _history(appt, "cancelled", call_uuid)
    _audit(db, appt, "cancelled", call_uuid)
    _changed(db, appt, "cancelled")
    db.commit()
    return appt
