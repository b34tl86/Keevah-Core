"""Put through: calls put through, by the person who took them and by department, warm or cold, and the tries nobody
answered or that were declined. One query of plain columns; nothing is decrypted."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from backend.models import CallLog, Disposition
from backend.schemas.reports import (
    BarRow,
    Column,
    ReportRequest,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services.reports.filters import (
    NO_DEPARTMENT,
    NO_DEPARTMENT_LABEL,
    OTHER_DEPARTMENTS_LABEL,
    card,
    department_cell,
    in_view,
    percent_text,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

NO_ONE = "No one by name"
COUNT_LABELS = {
    "put_through": "Put through", "warm": "Warm", "cold": "Cold", "not_answered": "Not answered",
    "declined": "Declined",
}
COUNTS = tuple(COUNT_LABELS)
MISSED = {"no_answer": "not_answered", "declined": "declined"}  # a try's outcome -> the column it counts in
_LAST = (NO_DEPARTMENT_LABEL, OTHER_DEPARTMENTS_LABEL)


def _columns(name: str) -> list[Column]:
    return [Column(key="name", label=name, kind="text"),
            *(Column(key=count, label=label, kind="int") for count, label in COUNT_LABELS.items())]


def _table(key: str, title: str, name: str, groups: dict[str, Counter[str]], last: tuple[str, ...] = ()) -> Table:
    order = sorted(groups, key=lambda label: (label in last, -groups[label]["put_through"], label))
    rows = [{"name": label, **{count: groups[label][count] for count in COUNTS}} for label in order]
    total = {"name": "Total", **{count: sum(row[count] for row in rows) for count in COUNTS}}
    return Table(key=key, title=title, columns=_columns(name), rows=rows, total=total, total_rows=len(rows), page=1,
                 page_size=max(len(rows), 1))


def _counted(attempt: dict) -> str | None:
    """The column a try counts in: one nobody answered or that was declined. A dial-out (a number dialled) and a
    takeover aren't tries to reach someone, so they never count."""
    if attempt.get("dialled") or attempt.get("style") == "takeover":
        return None
    return MISSED.get(attempt.get("outcome"))


def build_put_through(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    """The people and departments filters pick what counts, not which calls are read: a call put through counts
    under its person and department, and a try under its own, so a try that went to Ana on a call put through to Sam
    counts when the filter is Ana and not when it is Sam. Every other filter, and the scope, picks the calls."""
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    every = f.model_copy(update={"people": [], "departments": []})
    calls = db.execute(report_query(scope, every, period.start, period.end, [
        CallLog.disposition, CallLog.transfer_warm, CallLog.put_through_to, CallLog.department,
        CallLog.transfer_attempts], zone=ctx.time_zone))
    people: dict[str, Counter[str]] = {}
    departments: dict[str, Counter[str]] = {}

    def add(groups: dict[str, Counter[str]], label: str, *counts: str) -> None:
        tally = groups.setdefault(label, Counter())
        for count in counts:
            tally[count] += 1

    def chosen(person: str | None, department: str | None) -> bool:
        """The filters, on one call put through or one try: "none" is no department, as on the call log."""
        if f.people and person not in f.people:
            return False
        return not f.departments or (department or NO_DEPARTMENT) in f.departments

    def add_both(person: str | None, department: str | None, *counts: str) -> None:
        """A call or try with nobody named counts under "No one by name"; one outside the viewer's departments, under
        "Other departments"."""
        if chosen(person, department):
            add(people, (person or NO_ONE) if in_view(department, scope) else OTHER_DEPARTMENTS_LABEL, *counts)
            add(departments, department_cell(department, scope, ctx), *counts)

    for disposition, warm, person, department, attempts in calls:
        if disposition == Disposition.transferred:
            add_both(person, department, "put_through", "warm" if warm else "cold")
        for attempt in attempts or []:
            if (count := _counted(attempt)) is not None:
                add_both(attempt.get("person"), attempt.get("department"), count)

    by_person = _table("by_person", "By person", "Person", people, (OTHER_DEPARTMENTS_LABEL,))
    by_department = _table("by_department", "By department", "Department", departments, _LAST)
    totals = by_department.total
    put_through, warm_calls = totals["put_through"], totals["warm"]
    return ReportResult(
        key="put_through", title="Put through", subtitle="Calls put through, by person and by department",
        **report_header(f, period, ctx),
        cards=[card("put_through", "Put through", put_through),
               card("warm", "Warm", warm_calls,
                    f"{percent_text(warm_calls / put_through)} of put through" if put_through else None),
               card("not_answered", "Not answered", totals["not_answered"]),
               card("declined", "Declined", totals["declined"])],
        bars=StackedBars(
            title="Put through by department",
            series=[Series(key="warm", label="Warm"), Series(key="cold", label="Cold")],
            rows=[BarRow(label=row["name"], values=[row["warm"], row["cold"]], total=row["put_through"])
                  for row in by_department.rows if row["put_through"]]),
        tables=[by_person, by_department],
        truncated=False,
    )
