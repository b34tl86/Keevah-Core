"""The caller reports: Top and repeat callers, and Caller history (every call from one number). Both group or match on
the caller's number in standard form (caller_e164), need View call logs and one organisation, and never show the name,
company, reference or summary of a caller who has opted out. Only Caller history decrypts anything: the page's
summaries and action items, through call_detail.summaries."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.models import CallLog, Disposition
from backend.permissions import Cap
from backend.schemas.reports import Column, ReportFilters, ReportRequest, ReportResult, Table
from backend.services import caller_data, caller_numbers
from backend.services.reports.call_detail import over_limit, page_window, summaries
from backend.services.reports.filters import (
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    department_cell,
    in_view,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    shown_name,
    shown_number,
)
from backend.services.reports.refusals import REPORT_NOT_FOUND, Refused

if TYPE_CHECKING:
    from backend.schemas.reports import Period
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

NAME_CHUNK = 500  # the page's numbers per names query

TOP_COLUMNS = [
    Column(key="number", label="Caller number", kind="text"),
    Column(key="caller_name", label="Caller name", kind="text"),
    Column(key="caller_company", label="Company", kind="text"),
    Column(key="calls", label="Calls", kind="int"),
    Column(key="put_through", label="Put through", kind="int"),
    Column(key="messages", label="Messages", kind="int"),
    Column(key="first_call", label="First call", kind="datetime"),
    Column(key="last_call", label="Last call", kind="datetime"),
]
HISTORY_COLUMNS = [
    Column(key="started_at", label="Date and time", kind="datetime"),
    Column(key="outcome", label="Outcome", kind="text"),
    Column(key="department", label="Department", kind="text"),
    Column(key="duration_seconds", label="Length", kind="duration"),
    Column(key="caller_name", label="Caller name", kind="text"),
    Column(key="caller_company", label="Company", kind="text"),
    Column(key="reference_number", label="Reference", kind="text"),
    Column(key="intent_detected", label="Reason for calling", kind="text"),
    Column(key="put_through_to", label="Put through to", kind="text"),
    Column(key="ai_summary", label="Summary", kind="text"),
    Column(key="action_items", label="Action items", kind="text"),
]
# What an opted-out caller never shows (the custom report uses it too).
OPTED_OUT_HIDDEN = ("caller_name", "caller_company", "reference_number", "ai_summary", "action_items")

_CALLS = func.count().label("calls")
_LAST = func.max(CallLog.started_at).label("last_call")


def require_callers(scope: OrgScope) -> None:
    """Fail closed, whatever path got here: without View call logs, or in the all-organisations view, it is 404."""
    if not scope.can(Cap.CALLS_VIEW) or scope.tenant is None:
        raise Refused(404, REPORT_NOT_FOUND)


def _setup(scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> tuple[ReportFilters, Period]:
    require_callers(scope)
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    return f, resolve_period(f, ctx.time_zone, ctx.today)


# --- Top and repeat callers
def _repeat_callers(scope: OrgScope, f: ReportFilters, period: Period, ctx: ReportContext, columns: list):
    """Each number with two calls or more, in the filters and the viewer's access. A call with no number is never a
    caller."""
    return (report_query(scope, f, period.start, period.end, [CallLog.caller_e164, *columns], zone=ctx.time_zone,
                         where=[CallLog.caller_e164.is_not(None)])
            .group_by(CallLog.caller_e164).having(func.count() >= 2))


def count_top_callers(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> int:
    """The callers the report lists."""
    f, period = _setup(scope, req, ctx)
    return db.scalar(select(func.count()).select_from(_repeat_callers(scope, f, period, ctx, []).subquery())) or 0


def _names(db: Session, scope: OrgScope, f: ReportFilters, period: Period, ctx: ReportContext,
           numbers: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """Each number's name and company: the newest non-empty of each, from the calls the report counts."""
    names: dict[str, list[str | None]] = {n: [None, None] for n in numbers}
    for i in range(0, len(numbers), NAME_CHUNK):
        rows = db.execute(report_query(scope, f, period.start, period.end,
                                       [CallLog.caller_e164, CallLog.caller_name, CallLog.caller_company],
                                       zone=ctx.time_zone, where=[CallLog.caller_e164.in_(numbers[i:i + NAME_CHUNK])])
                          .order_by(CallLog.started_at.desc(), CallLog.id.desc()))
        for number, name, company in rows:
            found = names[number]
            found[0] = found[0] or name or None
            found[1] = found[1] or company or None
    return {n: (name, company) for n, (name, company) in names.items()}


def build_top_callers(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f, period = _setup(scope, req, ctx)
    first, size = page_window(req, ctx)
    total = count_top_callers(db, scope, req, ctx)
    put_through = func.sum(case((CallLog.disposition == Disposition.transferred, 1), else_=0))
    messages = func.sum(case((CallLog.disposition == Disposition.voicemail, 1), else_=0))
    page = db.execute(_repeat_callers(scope, f, period, ctx, [_CALLS, func.min(CallLog.started_at), _LAST,
                                                               put_through, messages])
                      .order_by(_CALLS.desc(), _LAST.desc(), CallLog.caller_e164)
                      .offset((first - 1) * size).limit(size)).all()
    numbers = [row[0] for row in page]
    names = _names(db, scope, f, period, ctx, numbers)
    opted_out = caller_data.opted_out_numbers(db, scope.tenant.id, numbers)
    rows = []
    for number, calls, first_call, last_call, put, left in page:
        name, company = (None, None) if number in opted_out else names[number]
        rows.append({"number": shown_number(number, f), "caller_name": shown_name(name, f),
                     "caller_company": shown_name(company, f), "calls": calls, "put_through": put or 0,
                     "messages": left or 0, "first_call": first_call, "last_call": last_call})
    return ReportResult(
        key="top_callers", title="Top and repeat callers", subtitle="Callers who rang more than once",
        **report_header(f, period, ctx),
        tables=[Table(key="callers", title="Callers", columns=TOP_COLUMNS, rows=rows, total_rows=total, page=first,
                      page_size=size)],
        truncated=over_limit(total, ctx),
    )


# --- Caller history
def history_number(filters: ReportFilters, scope: OrgScope) -> str | None:
    """The one number a Caller history is about, in standard form; None when what was typed isn't a phone number."""
    return caller_numbers.normalise(filters.caller_number, scope.tenant.country_code)


def _history(scope: OrgScope, f: ReportFilters, period: Period, ctx: ReportContext, number: str, columns: list):
    """Every call from the number: exact, on caller_e164, so "050…" and "+971…" are one caller. The raw caller_id
    clause of the caller-number filter is left out; the chips still say what was asked."""
    return report_query(scope, f.model_copy(update={"caller_number": None}), period.start, period.end, columns,
                        zone=ctx.time_zone, where=[CallLog.caller_e164 == number])


def count_caller_history(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> int:
    """The calls the report lists; none without a number (caller_e164 == None would be every call with no number)."""
    f, period = _setup(scope, req, ctx)
    number = history_number(f, scope)
    if number is None:
        return 0
    return db.scalar(_history(scope, f, period, ctx, number, [func.count()])) or 0


def build_caller_history(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f, period = _setup(scope, req, ctx)
    first, size = page_window(req, ctx)
    number = history_number(f, scope)
    rows: list[dict] = []
    total = 0
    if number is not None:
        total = count_caller_history(db, scope, req, ctx)
        page = db.execute(_history(scope, f, period, ctx, number, [
            CallLog.id, CallLog.started_at, CallLog.disposition, CallLog.department, CallLog.duration_seconds,
            CallLog.caller_name, CallLog.caller_company, CallLog.reference_number, CallLog.intent_detected,
            CallLog.put_through_to]).order_by(CallLog.started_at.desc(), CallLog.id.desc())
            .offset((first - 1) * size).limit(size)).mappings().all()
        hidden = caller_data.is_opted_out(db, scope.tenant.id, number)
        found = {} if hidden else summaries(db, scope, [call["id"] for call in page])
        for call in page:
            row = {
                "started_at": call["started_at"], "outcome": OUTCOME_LABELS[call["disposition"].value],
                "department": department_cell(call["department"], scope, ctx),
                "duration_seconds": call["duration_seconds"], "caller_name": shown_name(call["caller_name"], f),
                "caller_company": shown_name(call["caller_company"], f), "reference_number": call["reference_number"],
                "intent_detected": call["intent_detected"], "put_through_to": call["put_through_to"],
            }
            row["ai_summary"], row["action_items"] = found.get(call["id"], (None, None))
            if not in_view(call["department"], scope) and call["put_through_to"]:
                row["put_through_to"] = OTHER_DEPARTMENTS_LABEL
            if hidden:
                row.update(dict.fromkeys(OPTED_OUT_HIDDEN))
            rows.append(row)
    return ReportResult(
        key="caller_history", title="Caller history", subtitle="Every call from one number",
        **report_header(f, period, ctx),
        tables=[Table(key="calls", title="Calls", columns=HISTORY_COLUMNS, rows=rows, total_rows=total, page=first,
                      page_size=size)],
        truncated=over_limit(total, ctx),
    )
