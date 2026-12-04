"""Call detail: every call, one row each, with the columns of the call log's export and the report's own. Plain columns
for the page; summaries and action items, the only values decrypted, for the page's calls alone and only for those who
may read them in the call log."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, and_, false, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from backend.models import CallLog
from backend.permissions import Cap
from backend.schemas.reports import Column, ReportFilters, ReportRequest, ReportResult, Table
from backend.services.call_service import in_scope
from backend.services.reports import exporters
from backend.services.reports.filters import (
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    department_cell,
    in_view,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    shown_number,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

SUMMARY_CHUNK = 500  # page ids per summaries query, so a download of any size never sends one huge IN
CHUNK = 1_000  # rows of the long table read per query when a download is streamed; always read as call_detail.CHUNK

# Every column here whose value goes through shown_number must also be in MASKED_UNSORTABLE below (callback_number is
# masked too, but is not sortable). A new sortable number column is added to both.
SORTABLE: dict[str, InstrumentedAttribute] = {
    "started_at": CallLog.started_at, "caller_id": CallLog.caller_id, "caller_name": CallLog.caller_name,
    "caller_company": CallLog.caller_company, "disposition": CallLog.disposition,
    "duration_seconds": CallLog.duration_seconds, "department": CallLog.department,
    "put_through_to": CallLog.put_through_to, "transfer_wait_seconds": CallLog.transfer_wait_seconds,
    "returned_at": CallLog.returned_at,
}

_COLUMNS = [
    ("started_at", "Date and time", "datetime"),
    ("caller_id", "Caller number", "text"),
    ("caller_name", "Caller name", "text"),
    ("caller_company", "Company", "text"),
    ("reference_number", "Reference", "text"),
    ("intent_detected", "Reason for calling", "text"),
    ("disposition", "Outcome", "text"),
    ("duration_seconds", "Length", "duration"),
    ("department", "Department", "text"),
    ("put_through_to", "Put through to", "text"),
    ("transferred_to_extension", "Extension", "text"),
    ("transfer_warm", "Warm", "bool"),
    ("transfer_wait_seconds", "Wait", "duration"),
    ("after_hours", "After hours", "bool"),
    ("callback_number", "Callback number", "text"),
    ("returned_at", "Returned", "datetime"),
    ("is_test", "Test call", "bool"),
    ("flagged", "Asked for instructions", "bool"),
    ("needs_attention", "Needs attention", "bool"),
    ("spam", "Likely spam", "bool"),
]
LIMITED_UNSORTABLE = frozenset({"put_through_to", "department"})  # a department-limited sort would order the hidden names and departments
MASKED_UNSORTABLE = frozenset({"caller_id"})  # while numbers are masked, the order would give them away
_SUMMARY_COLUMNS = [("ai_summary", "Summary", "text"), ("action_items", "Action items", "text")]
COLUMNS = [Column(key=key, label=label, kind=kind, sortable=key in SORTABLE) for key, label, kind in _COLUMNS]
SUMMARY_COLUMNS = [Column(key=key, label=label, kind=kind) for key, label, kind in _SUMMARY_COLUMNS]

# The page's plain columns: the table's own, but spam (from spam_reason) and the summaries.
_PLAIN = (
    CallLog.id, CallLog.started_at, CallLog.caller_id, CallLog.caller_name, CallLog.caller_company,
    CallLog.reference_number, CallLog.intent_detected, CallLog.disposition, CallLog.duration_seconds,
    CallLog.department, CallLog.put_through_to, CallLog.transferred_to_extension, CallLog.transfer_warm,
    CallLog.transfer_wait_seconds, CallLog.after_hours, CallLog.callback_number, CallLog.returned_at, CallLog.is_test,
    CallLog.flagged, CallLog.needs_attention, CallLog.spam_reason,
)


def row_cap(ctx: ReportContext) -> int:
    """How many rows of the long table a download reads: the context's cap, else the usual limit (read when used)."""
    return exporters.EXPORT_ROW_LIMIT if ctx.row_cap is None else ctx.row_cap


def page_window(req: ReportRequest, ctx: ReportContext) -> tuple[int, int]:
    """The page and page size to read: none when the rows are streamed; for a download, every row up to the cap; else
    the page asked for on screen."""
    if ctx.streamed:
        return (1, 0)
    return (1, row_cap(ctx)) if ctx.for_export else (req.page, req.page_size)


def over_limit(total_rows: int, ctx: ReportContext) -> bool:
    """A download of this many rows would stop at the cap."""
    return total_rows > row_cap(ctx)


def summaries(db: Session, scope: OrgScope, ids: list[int]) -> dict[int, tuple[str | None, str | None]]:
    """The page's summaries and action items, a chunk of ids at a time. The ids come from a scoped query; the scope is
    applied again so that only an id it allows is ever decrypted."""
    found: dict[int, tuple[str | None, str | None]] = {}
    for i in range(0, len(ids), SUMMARY_CHUNK):
        for call_id, summary, items in db.execute(select(CallLog.id, CallLog.ai_summary, CallLog.action_items)
                                                  .where(*in_scope(scope), CallLog.id.in_(ids[i:i + SUMMARY_CHUNK]))):
            found[call_id] = (summary, "; ".join(items) if items else None)
    return found


def unsortable(scope: OrgScope, f: ReportFilters, masked: frozenset[str] = MASKED_UNSORTABLE) -> frozenset[str]:
    """The columns this viewer cannot sort by: a limited scope's hidden names, and `masked` (the numbers) while numbers
    are masked. The custom report passes its maskable fields."""
    return ((LIMITED_UNSORTABLE if scope.departments is not None else frozenset())
            | (masked if f.mask_numbers else frozenset()))


def resolve_sort(req: ReportRequest, f: ReportFilters, scope: OrgScope) -> tuple[InstrumentedAttribute, bool]:
    """The column and direction the long table is read in. `f` is the narrowed filters. A column the viewer cannot sort
    by (a hand-edited link), or none that exists, falls back to the usual order, newest first."""
    by = None if req.sort in unsortable(scope, f) else SORTABLE.get(req.sort or "started_at")
    return (SORTABLE["started_at"], True) if by is None else (by, req.desc)


def _rows(db: Session, page: Sequence, f: ReportFilters, scope: OrgScope, ctx: ReportContext) -> list[dict]:
    """The report's rows for these calls (each a mapping of _PLAIN's columns), summaries decrypted only with calls.view."""
    rows = [{
        **{key: call.get(key) for key, _, _ in _COLUMNS},  # in column order; the keys below replace their values
        "caller_id": shown_number(call["caller_id"], f), "callback_number": shown_number(call["callback_number"], f),
        "disposition": OUTCOME_LABELS[call["disposition"].value],
        "department": department_cell(call["department"], scope, ctx), "spam": call["spam_reason"] is not None,
    } for call in page]
    for row, call in zip(rows, page, strict=True):
        if not in_view(call["department"], scope):
            row["put_through_to"] = OTHER_DEPARTMENTS_LABEL if call["put_through_to"] else call["put_through_to"]
            row["transferred_to_extension"] = None
    if scope.can(Cap.CALLS_VIEW):  # the call log's rule for summaries
        found = summaries(db, scope, [call["id"] for call in page])
        for row, call in zip(rows, page, strict=True):
            row["ai_summary"], row["action_items"] = found.get(call["id"], (None, None))
    return rows


def keyset_after(by: ColumnElement, value, last_id: int, desc: bool, *,
                 id_column: ColumnElement = CallLog.id) -> ColumnElement[bool]:
    """The calls after one with this sort value and id, in the order resolve_sort picks (then id descending). SQLite puts
    NULLs first going up and last going down. `id_column` is the id as the query names it (a subquery's column)."""
    if value is None:
        same = and_(by.is_(None), id_column < last_id)
        beyond = false() if desc else by.is_not(None)
    else:
        same = and_(by == value, id_column < last_id)
        beyond = or_(by < value, by.is_(None)) if desc else by > value
    return or_(same, beyond)


def build_call_detail(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    total = db.scalar(report_query(scope, f, period.start, period.end, [func.count()], zone=ctx.time_zone)) or 0
    first, size = page_window(req, ctx)
    by, desc = resolve_sort(req, f, scope)
    page = db.execute(report_query(scope, f, period.start, period.end, _PLAIN, zone=ctx.time_zone)
                      .order_by(by.desc() if desc else by.asc(), CallLog.id.desc())
                      .offset((first - 1) * size).limit(size)).mappings().all()
    rows = _rows(db, page, f, scope, ctx)
    blocked = unsortable(scope, f)
    columns = [c.model_copy(update={"sortable": False}) if c.key in blocked else c for c in COLUMNS]
    if scope.can(Cap.CALLS_VIEW):
        columns = [*columns, *SUMMARY_COLUMNS]
    return ReportResult(
        key="call_detail", title="Call detail", subtitle="Every call, one row each",
        **report_header(f, period, ctx),
        tables=[Table(key="calls", title="Calls", columns=columns, rows=rows, total_rows=total, page=first,
                      page_size=size)],
        truncated=over_limit(total, ctx),
    )


def stream_call_detail(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> Iterator[list[dict]]:
    """The long table's rows, CHUNK at a time, up to the cap, each read its own query and followed by a commit so a long
    download never holds a read open. Scoped, narrowed, ordered and masked exactly as build_call_detail."""
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    by, desc = resolve_sort(req, f, scope)
    left, last = row_cap(ctx), None
    while left > 0:
        size = min(CHUNK, left)
        query = report_query(scope, f, period.start, period.end, [*_PLAIN, by.label("_sort")], zone=ctx.time_zone)
        if last is not None:
            query = query.where(keyset_after(by, last[0], last[1], desc))
        page = db.execute(query.order_by(by.desc() if desc else by.asc(), CallLog.id.desc()).limit(size)).mappings().all()
        rows = _rows(db, page, f, scope, ctx)
        db.commit()
        if rows:
            yield rows
        if len(page) < size:
            return
        left -= size
        last = (page[-1]["_sort"], page[-1]["id"])
