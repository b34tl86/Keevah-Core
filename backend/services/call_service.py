import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, Select, case, exists, false, func, literal_column, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.models import CallLog, Disposition, Tenant, Transcript
from backend.schemas.call_log import CallLogIngest
from backend.services import (
    call_blocking,
    call_facts,
    call_recording,
    call_tally,
    caller_data,
    contacts,
    local_time,
    phone_numbers,
    returning_callers,
    test_calls,
)
from backend.services.knowledge import questions as knowledge_questions

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

CALL_NOT_FOUND = "Call log not found"


@dataclass
class CallLogFilters:
    """What the person asked for. Which organisation, and which of its departments, is the scope's business."""
    q: str | None = None
    caller_id: str | None = None
    caller_name: str | None = None
    caller_company: str | None = None
    reference_number: str | None = None
    disposition: Disposition | None = None
    date_from: date | None = None
    date_to: date | None = None
    flagged: bool | None = None  # only calls where the caller asked for the instructions (issue #7)
    needs_attention: bool | None = None  # only calls with a frustrated or stuck caller (issue #42)
    spam: bool | None = None  # only calls flagged as likely spam (issue #35)
    language: str | None = None  # only calls where this language (ISO 639-1) was spoken (#54)
    return_calls: bool | None = None  # only calls from someone ringing back a colleague (#58)
    meetings: bool | None = None  # only meetings (#57)


def department_clause(tenant: Tenant, departments: frozenset[str]) -> ColumnElement[bool]:
    """Calls offered to, or about, any of these departments: one named in transfer_attempts (calls since v1.0), the
    call's own department, or put through to one's extension (older calls, through the organisation's current
    extensions). A name the organisation no longer has still matches the calls recorded under it; an empty set
    matches nothing."""
    if not departments:
        return false()
    names = sorted(departments)
    attempt = func.json_each(CallLog.transfer_attempts).table_valued("value").alias("attempt")
    offered = exists(select(literal_column("1")).select_from(attempt)
                     .where(func.json_extract(attempt.c.value, "$.department").in_(names)))
    extensions = sorted({ext for name, ext in (tenant.department_extensions or {}).items() if name in departments and ext})
    about = CallLog.department.in_(names)
    if not extensions:
        return or_(offered, about)
    return or_(offered, about, CallLog.transferred_to_extension.in_(extensions))


def _contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


_NUMBER_LIKE = re.compile(r"[\d\s+()\-]+")
_NUMBER_SEPARATORS = re.compile(r"[\s()\-]")


def _caller_id_match(value: str):
    """caller_id contains `value`. A number copied from the screen ("+971 50 555 0101") is matched in the stored
    compact form ("+971505550101") too, so spaces, hyphens and brackets are dropped from it first."""
    raw = CallLog.caller_id.ilike(_contains(value), escape="\\")
    if _NUMBER_LIKE.fullmatch(value) and sum(c.isdigit() for c in value) >= 3:
        compact = _NUMBER_SEPARATORS.sub("", value)
        if compact != value:
            return or_(raw, CallLog.caller_id.ilike(_contains(compact), escape="\\"))
    return raw


def in_scope(scope: "OrgScope") -> list[ColumnElement[bool]]:
    """The calls a scope may see: its organisation's (every organisation's for an operator naming none), and
    for a department-limited person only their departments' calls."""
    where: list[ColumnElement[bool]] = []
    if scope.tenant is not None:
        where.append(CallLog.tenant_id == scope.tenant.id)
        if scope.departments is not None:
            where.append(department_clause(scope.tenant, scope.departments))
    return where


def scoped_query(scope: "OrgScope", filters: CallLogFilters) -> Select:
    query = select(CallLog).where(*in_scope(scope))

    if filters.caller_id:
        query = query.where(_caller_id_match(filters.caller_id))
    for column, value in (
        (CallLog.caller_name, filters.caller_name),
        (CallLog.caller_company, filters.caller_company),
        (CallLog.reference_number, filters.reference_number),
    ):
        if value:
            query = query.where(column.ilike(_contains(value), escape="\\"))
    if filters.q:
        pattern = _contains(filters.q)
        query = query.where(or_(
            _caller_id_match(filters.q),
            CallLog.caller_name.ilike(pattern, escape="\\"),
            CallLog.caller_company.ilike(pattern, escape="\\"),
            CallLog.reference_number.ilike(pattern, escape="\\"),
            CallLog.intent_detected.ilike(pattern, escape="\\"),
        ))
    if filters.disposition:
        query = query.where(CallLog.disposition == filters.disposition)
    if filters.flagged:
        query = query.where(CallLog.flagged.is_(True))
    if filters.spam:
        query = query.where(CallLog.spam_reason.is_not(None))
    if filters.return_calls:
        query = query.where(CallLog.return_call_matched.is_(True))
    if filters.meetings:
        query = query.where(CallLog.kind == "meeting")
    if filters.needs_attention:
        query = query.where(CallLog.needs_attention.is_(True))
    if filters.language:
        spoken = func.json_each(CallLog.languages).table_valued("value").alias("spoken")
        query = query.where(exists(select(literal_column("1")).select_from(spoken)
                                   .where(spoken.c.value == filters.language)))
    start, end = local_time.day_bounds(filters.date_from, filters.date_to, scope.zone)
    if start:
        query = query.where(CallLog.started_at >= start)
    if end:
        query = query.where(CallLog.started_at < end)
    return query


def list_call_logs(
    db: Session, scope: "OrgScope", filters: CallLogFilters, page: int, page_size: int
) -> tuple[list[CallLog], int]:
    query = scoped_query(scope, filters)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.order_by(CallLog.started_at.desc(), CallLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(items), total


def compute_metrics(db: Session, scope: "OrgScope", active_calls: int) -> dict:
    today = local_time.today(scope.zone)
    todays = scoped_query(scope, CallLogFilters(date_from=today)).where(
        CallLog.is_test.is_(False), CallLog.disposition != Disposition.blocked).subquery()
    total, avg_duration, transferred = db.execute(select(
        func.count(),
        func.avg(todays.c.duration_seconds),
        func.sum(case((todays.c.disposition == Disposition.transferred, 1), else_=0)),
    )).one()
    return {
        "calls_today": total,
        "active_calls": active_calls,
        "avg_duration_seconds": round(avg_duration or 0),
        "transfer_rate": round((transferred or 0) / total, 3) if total else 0.0,
    }


def get_call_log(db: Session, scope: "OrgScope", call_id: int, detail: str = CALL_NOT_FOUND) -> CallLog:
    """One call the scope may see. Another organisation's call, or another department's, answers 404 exactly like
    a missing one, so a call's existence never leaks."""
    log = db.scalar(select(CallLog).options(selectinload(CallLog.transcripts))
                    .where(CallLog.id == call_id, *in_scope(scope)))
    if log is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail)
    return log


def contact_names(db: Session, logs: list[CallLog]) -> dict[int, str]:
    """{call id: the caller's name from Contacts} for the calls that have no name of their own: the number is a
    contact, so Call logs show who it is instead of "Unknown caller". A caller who asked not to be recorded (#37) is
    never named here. One look-up per organisation on the page."""
    unnamed: dict[int, list[CallLog]] = {}
    for log in logs:
        if not log.caller_name and log.caller_e164:
            unnamed.setdefault(log.tenant_id, []).append(log)
    out: dict[int, str] = {}
    for tenant_id, calls in unnamed.items():
        numbers = {c.caller_e164 for c in calls}
        names = contacts.names_for(db, tenant_id, numbers - caller_data.opted_out_numbers(db, tenant_id, numbers))
        out.update({c.id: names[c.caller_e164] for c in calls if c.caller_e164 in names})
    return out


def contact_companies(db: Session, logs: list[CallLog]) -> dict[int, str]:
    """{call id: the company saved on the caller's contact}, for any call (the call's own company still wins where
    it is shown). A caller who asked not to be recorded (#37) gets none."""
    by_tenant: dict[int, list[CallLog]] = {}
    for log in logs:
        if log.caller_e164:
            by_tenant.setdefault(log.tenant_id, []).append(log)
    out: dict[int, str] = {}
    for tenant_id, calls in by_tenant.items():
        numbers = {c.caller_e164 for c in calls}
        companies = contacts.companies_for(db, tenant_id, numbers - caller_data.opted_out_numbers(db, tenant_id, numbers))
        out.update({c.id: companies[c.caller_e164] for c in calls if c.caller_e164 in companies})
    return out


def _remember_caller(db: Session, tenant_id: int, log: CallLog) -> None:
    """Count the call on the caller's contact, or save them as one (issue #41). Its own savepoint: a problem here is
    logged and never loses the call."""
    try:
        with db.begin_nested():
            returning_callers.after_call(db, db.get(Tenant, tenant_id), log)
    except Exception:
        logger.exception("Couldn't update the contact for call %s", log.call_uuid)


def _keep_recording(log: CallLog, tenant_id: int, data: CallLogIngest) -> str | None:
    """Store the call's recording (#32) and link it; one that can't be kept leaves a note instead and never fails the
    call's record. Judged by the call as it started, not by the setting now. The bytes are never logged."""
    note = (data.recording_note or "")[:call_recording.NOTE_MAX] or None
    if data.recording is not None:
        opus, why = call_recording.decode(data.recording)
        if opus is not None:
            try:
                log.recording_name = call_recording.save(tenant_id, opus)
            except OSError:
                logger.exception("Couldn't store the recording of call %s", log.call_uuid)
                opus, why = None, call_recording.BAD_DATA_NOTE
            else:
                log.recording_seconds = call_recording.seconds_of(opus, log.duration_seconds)
        if opus is None:
            note = why
    log.recording_note = note
    return log.recording_name


def ingest_call(db: Session, tenant_id: int, data: CallLogIngest) -> tuple[CallLog, bool]:
    """Store a finished call. Returns (log, created); re-sending the same call_uuid is a no-op."""
    if data.call_uuid:
        existing = db.scalar(select(CallLog).where(CallLog.call_uuid == data.call_uuid))
        if existing is not None:
            return existing, False

    log = CallLog(tenant_id=tenant_id, **data.model_dump(exclude={
        "meeting", "transcripts", "unanswered_questions", "security_flags", "department_noted", "summary_department",
        "transfer_wait_seconds", "recording", "recording_note"}))
    if not log.caller_line_type:
        tenant_row = db.get(Tenant, tenant_id)
        log.caller_line_type = phone_numbers.line_type(log.caller_id, tenant_row.country_code if tenant_row else None)
    if data.security_flags:
        log.flagged = True
        log.security_flags = [flag.model_dump() for flag in data.security_flags]
    log.meeting = data.meeting.model_dump(mode="json") if data.meeting else None
    log.needs_attention = bool(data.needs_attention or data.attention_reason)
    log.return_call_matched = data.return_call is not None  # kept even for an opted-out caller: no words, no name
    log.transcripts = [Transcript(**t.model_dump()) for t in data.transcripts]
    said = contacts.tidy(data.caller_say_as)  # how the caller says their name (#68): plain letters, or nothing
    log.caller_say_as = said if said and contacts.say_as_problem(said) is None else None
    tenant = db.get(Tenant, tenant_id)
    call_facts.fill_report_fields(log, tenant, noted_department=data.department_noted,
                                  summary_department=data.summary_department, wait_seconds=data.transfer_wait_seconds)
    # A number that asked not to be recorded or transcribed (issue #37): the call keeps its time and outcome only,
    # its questions aren't kept, and the caller is never saved as a contact.
    private = caller_data.is_opted_out(db, tenant_id, log.caller_e164)
    if not private and not log.caller_name and log.caller_e164:  # a saved contact: their name, as saved
        log.caller_name = contacts.names_for(db, tenant_id, [log.caller_e164]).get(log.caller_e164)
    if private:
        caller_data.keep_private(log)
        if log.meeting:  # their name stays out of the meeting's people too (#57); no notes are emailed either
            log.meeting = {**log.meeting, "people": [{**p, "label": "Caller"} if p.get("kind") == "caller" else p
                                                     for p in log.meeting.get("people") or []]}
    # A test call from Setup (its call_uuid claimed a test's token) is marked before anything counts it: a test is
    # neither usage nor a question for "Couldn't answer".
    test = test_calls.claimed_by(db, tenant_id, data.call_uuid)
    log.is_test = test is not None
    # Likely spam (issue #35), judged before the call is added so its counts are of earlier calls.
    call_blocking.assess_spam(db, tenant, log, said_anything=any(
        t.speaker.value == "caller" and t.text.strip() for t in data.transcripts))
    stored = None if private else _keep_recording(log, tenant_id, data)
    try:
        db.add(log)
        call_tally.record(db, tenant, log)
        if not log.is_test and not private:
            for question in data.unanswered_questions:  # same transaction as the call; replays returned above
                knowledge_questions.record(db, tenant_id, question, data.disposition.value)
        if test is not None:
            db.flush()  # the call's id, for the test
            test_calls.finish(db, test, log)
        if not private:
            _remember_caller(db, tenant_id, log)
        db.commit()
    except BaseException:  # nothing was saved: the recording must not outlive the call's record
        if stored:
            call_recording.delete(tenant_id, stored)
        raise
    db.refresh(log)
    return log, True
