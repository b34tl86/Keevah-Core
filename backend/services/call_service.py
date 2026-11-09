import re
from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.models import CallLog, Disposition, Tenant, Transcript, User, UserRole
from backend.schemas.call_log import CallLogIngest
from backend.services import call_tally, local_time, test_calls
from backend.services.knowledge import questions as knowledge_questions


@dataclass
class CallLogFilters:
    q: str | None = None
    caller_id: str | None = None
    caller_name: str | None = None
    caller_company: str | None = None
    reference_number: str | None = None
    disposition: Disposition | None = None
    date_from: date | None = None
    date_to: date | None = None
    tenant_id: int | None = None  # honoured for super-admins only
    flagged: bool | None = None  # only calls where the caller asked for the instructions (issue #7)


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


def scoped_query(user: User, filters: CallLogFilters) -> Select:
    query = select(CallLog)
    if user.role != UserRole.super_admin:
        query = query.where(CallLog.tenant_id == user.tenant_id)
    elif filters.tenant_id is not None:
        query = query.where(CallLog.tenant_id == filters.tenant_id)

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
    start, end = local_time.day_bounds(filters.date_from, filters.date_to, local_time.user_zone(user))
    if start:
        query = query.where(CallLog.started_at >= start)
    if end:
        query = query.where(CallLog.started_at < end)
    return query


def list_call_logs(
    db: Session, user: User, filters: CallLogFilters, page: int, page_size: int
) -> tuple[list[CallLog], int]:
    query = scoped_query(user, filters)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(
        query.order_by(CallLog.started_at.desc(), CallLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return list(items), total


def compute_metrics(db: Session, user: User, active_calls: int, tenant_id: int | None = None) -> dict:
    today = local_time.today(local_time.user_zone(user))
    todays = scoped_query(user, CallLogFilters(date_from=today, tenant_id=tenant_id)).where(
        CallLog.is_test.is_(False)).subquery()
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


def get_call_log(db: Session, user: User, call_id: int) -> CallLog:
    log = db.scalar(select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_id))
    if log is None or (user.role != UserRole.super_admin and log.tenant_id != user.tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call log not found")
    return log


def ingest_call(db: Session, tenant_id: int, data: CallLogIngest) -> tuple[CallLog, bool]:
    """Store a finished call. Returns (log, created); re-sending the same call_uuid is a no-op."""
    if data.call_uuid:
        existing = db.scalar(select(CallLog).where(CallLog.call_uuid == data.call_uuid))
        if existing is not None:
            return existing, False

    log = CallLog(tenant_id=tenant_id, **data.model_dump(exclude={"transcripts", "unanswered_questions", "security_flags"}))
    if data.security_flags:
        log.flagged = True
        log.security_flags = [flag.model_dump() for flag in data.security_flags]
    log.transcripts = [Transcript(**t.model_dump()) for t in data.transcripts]
    # A test call from Setup (its call_uuid claimed a test's token) is marked before anything counts it: a test is
    # neither usage nor a question for "Couldn't answer".
    test = test_calls.claimed_by(db, tenant_id, data.call_uuid)
    log.is_test = test is not None
    db.add(log)
    call_tally.record(db, db.get(Tenant, tenant_id), log)
    if not log.is_test:
        for question in data.unanswered_questions:  # same transaction as the call; replays returned above
            knowledge_questions.record(db, tenant_id, question, data.disposition.value)
    if test is not None:
        db.flush()  # the call's id, for the test
        test_calls.finish(db, test, log)
    db.commit()
    db.refresh(log)
    return log, True
