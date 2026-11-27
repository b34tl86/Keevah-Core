"""Staff dial-out: outside calls staff made through Keeva, by person. A dial-out is a try on a call with a number
dialled. The people and departments filters pick tries, not calls, as in Put through. Plain columns only; nothing is
decrypted."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from backend.models import CallLog
from backend.schemas.reports import Column, Period, ReportFilters, ReportRequest, ReportResult, Table
from backend.services.reports.call_detail import over_limit, page_window
from backend.services.reports.filters import (
    OTHER_DEPARTMENTS_LABEL,
    person_cell,
    picked,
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

COUNT_LABELS = {"put_through": "Put through", "not_answered": "Not answered"}
ANSWERED = ("put_through", "accepted")

_attempt = func.json_each(CallLog.transfer_attempts).table_valued("value").alias("attempt")
DIALLED_OUT = exists(select(_attempt.c.value).where(func.json_extract(_attempt.c.value, "$.dialled").is_not(None)))

CALL_COLUMNS = [
    Column(key="started_at", label="Date and time", kind="datetime"),
    Column(key="person", label="Person", kind="text"),
    Column(key="dialled", label="Number dialled", kind="text"),
    Column(key="contact", label="Saved as", kind="text"),
    Column(key="outcome", label="Outcome", kind="text"),
]
PERSON_COLUMNS = [
    Column(key="name", label="Person", kind="text"),
    *(Column(key=key, label=label, kind="int") for key, label in COUNT_LABELS.items()),
    Column(key="total", label="Tries", kind="int"),
]


def _tries(db: Session, scope: OrgScope, req: ReportRequest,
           ctx: ReportContext) -> tuple[ReportFilters, Period, list[tuple[datetime, str, dict]]]:
    """The narrowed filters, the period, and every dial-out the filters pick, newest call first: its call's start,
    the person as the viewer may see them (person_cell) and the try itself."""
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    every = f.model_copy(update={"people": [], "departments": []})  # they pick tries, not calls
    calls = db.execute(report_query(scope, every, period.start, period.end,
                                    [CallLog.started_at, CallLog.transfer_attempts], zone=ctx.time_zone,
                                    where=[DIALLED_OUT]).order_by(CallLog.started_at.desc(), CallLog.id.desc()))
    tries = []
    for started_at, attempts in calls:
        for attempt in attempts or []:
            if not attempt.get("dialled"):
                continue
            person = attempt.get("person")
            department = ctx.people_departments.get(person) if person else None
            if picked(f, person, department):
                tries.append((started_at, person_cell(person, department, scope), attempt))
    return f, period, tries


def _listed(tries: list[tuple[datetime, str, dict]]) -> list[tuple[datetime, str, dict]]:
    """The tries the Calls table lists: never one by someone in another department."""
    return [t for t in tries if t[1] != OTHER_DEPARTMENTS_LABEL]


def count_dial_out(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> int:
    """The rows of the Calls table: the dial-outs the filters pick that the viewer may see."""
    return len(_listed(_tries(db, scope, req, ctx)[2]))


def _outcome(attempt: dict) -> str:
    return "put_through" if attempt.get("outcome") in ANSWERED else "not_answered"


def build_staff_dial_out(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f, period, tries = _tries(db, scope, req, ctx)
    people: dict[str, Counter[str]] = {}
    for _, name, attempt in tries:
        people.setdefault(name, Counter())[_outcome(attempt)] += 1
    order = sorted(people, key=lambda n: (n == OTHER_DEPARTMENTS_LABEL, -sum(people[n].values()), n))
    by_person = [{"name": name, **{key: people[name][key] for key in COUNT_LABELS},
                  "total": sum(people[name].values())} for name in order]
    total = {"name": "Total", **{key: sum(row[key] for row in by_person) for key in (*COUNT_LABELS, "total")}}

    listed = _listed(tries)
    first, size = page_window(req, ctx)
    rows = [{"started_at": started_at, "person": name, "dialled": shown_number(attempt.get("dialled"), f),
             "contact": shown_name(attempt.get("contact"), f), "outcome": COUNT_LABELS[_outcome(attempt)]}
            for started_at, name, attempt in listed[(first - 1) * size:first * size]]
    return ReportResult(
        key="staff_dial_out", title="Staff dial-out", subtitle="Outside calls staff made through Keeva",
        **report_header(f, period, ctx),
        tables=[  # the long table first: downloads, the row cap and paging read tables[0] (preflight F3)
            Table(key="calls", title="Calls", columns=CALL_COLUMNS, rows=rows, total_rows=len(listed), page=first,
                  page_size=size),
            Table(key="by_person", title="By person", columns=PERSON_COLUMNS, rows=by_person, total=total,
                  total_rows=len(by_person), page=1, page_size=max(len(by_person), 1)),
        ],
        truncated=over_limit(len(listed), ctx),
    )
