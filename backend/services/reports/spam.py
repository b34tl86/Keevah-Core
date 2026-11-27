"""Spam and blocked: the calls that were blocked or looked like spam, and why, and the organisation's own block list
for those who may manage it. The platform's list never shows. Plain columns only; nothing is decrypted."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.models import CallBlockEntry, CallLog, Disposition
from backend.permissions import Cap
from backend.schemas.reports import Column, ReportFilters, ReportRequest, ReportResult, Table
from backend.services.reports.call_detail import over_limit, page_window
from backend.services.reports.filters import (
    OUTCOME_LABELS,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    shown_name,
    shown_number,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

# Why a call is here: a blocked call's end reason, else its likely-spam reason. In the order the reasons table lists.
REASONS: dict[str, str] = {
    "blocked_hang_up": "Blocked: hung up",
    "blocked_message": "Blocked: played a message",
    "blocked_fallback": "Blocked: sent to the fallback",
    "blocked": "Blocked",
    "no_speech": "Likely spam: said nothing",
    "short_repeat": "Likely spam: very short calls, again and again",
    "many_calls": "Likely spam: many calls in a short time",
}
_BLOCKED = ("blocked_hang_up", "blocked_message", "blocked_fallback")
LISTED = or_(CallLog.disposition == Disposition.blocked, CallLog.spam_reason.is_not(None))

KINDS = {"number": "This number", "prefix": "Numbers starting with"}
SOURCES = {"manual": "By hand", "call": "From a call", "auto": "Automatically, as likely spam"}

CALL_COLUMNS = [
    Column(key="started_at", label="Date and time", kind="datetime"),
    Column(key="caller_id", label="Caller number", kind="text"),
    Column(key="caller_id_name", label="Caller ID name", kind="text"),
    Column(key="outcome", label="Outcome", kind="text"),
    Column(key="reason", label="Why", kind="text"),
]
REASON_COLUMNS = [Column(key="reason", label="Why", kind="text"), Column(key="calls", label="Calls", kind="int")]
BLOCK_COLUMNS = [
    Column(key="label", label="Number", kind="text"),
    Column(key="kind", label="Matches", kind="text"),
    Column(key="source", label="Added", kind="text"),
    Column(key="blocked_calls", label="Calls blocked, all time", kind="int"),
    Column(key="last_blocked_at", label="Last blocked", kind="datetime"),
]
_REASON_OF = (CallLog.disposition, CallLog.end_reason, CallLog.spam_reason)


def reason_key(disposition: Disposition, end_reason: str | None, spam_reason: str | None) -> str | None:
    """A blocked call's end reason (any other end reason is plain "blocked"), else its likely-spam reason."""
    if disposition == Disposition.blocked:
        return end_reason if end_reason in _BLOCKED else "blocked"
    return spam_reason


def _reason_text(key: str | None) -> str | None:
    return REASONS.get(key, "Likely spam") if key is not None else None  # a reason this version doesn't know yet


def count_spam(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> int:
    """The calls the report lists: blocked or likely spam, in the filters and the viewer's access."""
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    return db.scalar(report_query(scope, f, period.start, period.end, [func.count()], zone=ctx.time_zone,
                                  where=[LISTED])) or 0


def _block_list(db: Session, scope: OrgScope, f: ReportFilters) -> Table:
    """The organisation's own block entries, most used first. Never the platform's (tenant None) or the allow list."""
    entries = db.scalars(select(CallBlockEntry)
                         .where(CallBlockEntry.tenant_id == scope.tenant.id, CallBlockEntry.list == "block")
                         .order_by(CallBlockEntry.blocked_calls.desc(), CallBlockEntry.id)).all()
    rows = [{"label": shown_number(e.label, f), "kind": KINDS.get(e.kind, e.kind),
             "source": SOURCES.get(e.source, e.source), "blocked_calls": e.blocked_calls,
             "last_blocked_at": e.last_blocked_at} for e in entries]
    return Table(key="block_list", title="Block list", columns=BLOCK_COLUMNS, rows=rows, total_rows=len(rows), page=1,
                 page_size=max(len(rows), 1))


def build_spam_and_blocked(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    first, size = page_window(req, ctx)

    def query(columns):
        return report_query(scope, f, period.start, period.end, columns, zone=ctx.time_zone, where=[LISTED])

    reasons: Counter[str] = Counter()
    for disposition, end_reason, spam_reason, calls in db.execute(query([*_REASON_OF, func.count()])
                                                                   .group_by(*_REASON_OF)):
        reasons[_reason_text(reason_key(disposition, end_reason, spam_reason))] += calls
    total = sum(reasons.values())
    page = db.execute(query([CallLog.started_at, CallLog.caller_id, CallLog.caller_id_name, *_REASON_OF])
                      .order_by(CallLog.started_at.desc(), CallLog.id.desc()).offset((first - 1) * size).limit(size))
    rows = [{"started_at": started_at, "caller_id": shown_number(caller_id, f), "caller_id_name": shown_name(caller_id_name, f),
             "outcome": OUTCOME_LABELS[disposition.value],
             "reason": _reason_text(reason_key(disposition, end_reason, spam_reason))}
            for started_at, caller_id, caller_id_name, disposition, end_reason, spam_reason in page]
    # Only the reasons with calls, in REASONS order (preflight F27); one this version doesn't know comes last.
    order = [*REASONS.values(), "Likely spam"]
    by_reason = [{"reason": reason, "calls": reasons[reason]} for reason in order if reasons[reason]]
    tables = [
        Table(key="calls", title="Calls", columns=CALL_COLUMNS, rows=rows, total_rows=total, page=first, page_size=size),
        Table(key="reasons", title="By reason", columns=REASON_COLUMNS, rows=by_reason,
              total={"reason": "Total", "calls": total}, total_rows=len(by_reason), page=1,
              page_size=max(len(by_reason), 1)),
    ]
    if scope.tenant is not None and scope.can(Cap.CALLS_BLOCK):
        tables.append(_block_list(db, scope, f))
    return ReportResult(
        key="spam_and_blocked", title="Spam and blocked", subtitle="Blocked calls and likely spam",
        **report_header(f, period, ctx), tables=tables, truncated=over_limit(total, ctx),
    )
