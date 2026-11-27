"""What a report is built with, and which reports there are."""
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from backend.permissions import Cap
from backend.schemas.reports import ReportFilters, ReportRequest, ReportResult
from backend.services import caller_numbers
from backend.services.reports.call_detail import build_call_detail, stream_call_detail
from backend.services.reports.department_summary import build_department_summary
from backend.services.reports.dial_out import build_staff_dial_out, count_dial_out
from backend.services.reports.filters import report_header, resolve_period, scoped_filters
from backend.services.reports.messages import build_messages_and_missed, count_messages, stream_messages
from backend.services.reports.peak_hours import build_peak_hours
from backend.services.reports.period_summary import build_period_summary
from backend.services.reports.put_through import build_put_through
from backend.services.reports.refusals import (
    LIST_TOO_BIG_TO_QUEUE,
    NEED_NUMBER,
    NOTHING_READABLE,
    ONE_ORGANISATION,
    ONE_ORGANISATION_LIST,
    PREPARING,
    REPORT_NOT_FOUND,
    Refused,
)
from backend.services.reports.spam import build_spam_and_blocked, count_spam
from backend.services.scope import OrgScope


@dataclass(frozen=True)
class ReportContext:
    """Who a report is for and how it reads, worked out once per request."""

    organisation: str
    generated_by: str
    time_zone: str
    today: date
    department_labels: dict[str, str]
    # The department keys the viewer can see, never "none"; an operator on every organisation gets them all.
    # Drives "Departments: all (N)"; empty gives "Departments: all".
    departments: tuple[str, ...]
    organisation_count: int | None = None  # None for a member (no Organisation chip); an operator's organisations
    for_export: bool = False
    # Each staff name in view to its department, for narrowing a limited viewer's person filter.
    people_departments: dict[str, str | None] = field(default_factory=dict)
    # How many rows of the long table to read; None is exporters.EXPORT_ROW_LIMIT, read when used.
    row_cap: int | None = None
    # True builds the head only; the long table's rows come from ReportDef.stream.
    streamed: bool = False


@dataclass(frozen=True)
class ReportDef:
    key: str
    title: str
    description: str
    build: Callable[[Session, OrgScope, ReportRequest, ReportContext], ReportResult]
    # The rows the long table would hold, for the cap; None counts every call the filters match (render.count_rows).
    count: Callable[[Session, OrgScope, ReportRequest, ReportContext], int] | None = None
    stream: Callable[[Session, OrgScope, ReportRequest, ReportContext], Iterator[list[dict]]] | None = None
    needs: Cap | None = None  # a capability beyond reports.view; without it the report is hidden and answers 404
    callers: bool = False  # groups or matches callers: needs one organisation and every caller number filled
    needs_number: bool = False  # about one caller: needs a caller number that reads as a phone number


__all__ = ["LIST_TOO_BIG_TO_QUEUE", "NEED_NUMBER", "NOTHING_READABLE", "ONE_ORGANISATION", "ONE_ORGANISATION_LIST",
           "PREPARING", "REPORTS", "REPORT_NOT_FOUND", "Refused", "ReportContext", "ReportDef", "check", "preparing",
           "runnable", "waits"]


def runnable(report: ReportDef, scope: OrgScope) -> bool:
    """Whether this person may run the report at all. Those who can't are never shown it."""
    return report.needs is None or scope.can(report.needs)


def check(report: ReportDef, filters: ReportFilters, scope: OrgScope, *, queued: bool = False) -> ReportFilters:
    """The one place that decides whether a report runs as asked: the filters with the scope's organisation and the
    number list normalised, or Refused. `queued`: the download will be a background job, which never takes a list."""
    if not runnable(report, scope):
        raise Refused(404, REPORT_NOT_FOUND)
    filters = filters.model_copy(update={"tenant_id": scope.tenant_id})
    if filters.number_list:
        if scope.tenant is None:
            raise Refused(422, ONE_ORGANISATION_LIST)
        if queued:
            raise Refused(422, LIST_TOO_BIG_TO_QUEUE)
        numbers = caller_numbers.normalise_list(filters.number_list, scope.tenant.country_code)
        if not numbers:  # never widened to every caller
            raise Refused(422, NOTHING_READABLE)
        filters = filters.model_copy(update={"number_list": numbers})
    if report.callers and scope.tenant is None:
        raise Refused(422, ONE_ORGANISATION)
    if report.needs_number and caller_numbers.normalise(
            filters.caller_number, scope.tenant.country_code if scope.tenant is not None else None) is None:
        raise Refused(422, NEED_NUMBER)
    return filters


def waits(db: Session, report: ReportDef, filters: ReportFilters) -> bool:
    """The report needs caller numbers that are still being filled in."""
    return (report.callers or bool(filters.number_list)) and not caller_numbers.ready(db)


def preparing(report: ReportDef, filters: ReportFilters, scope: OrgScope, ctx: ReportContext) -> ReportResult:
    """The report's header and chips with no figures yet: caller numbers are still being prepared."""
    f = scoped_filters(filters, scope, ctx.people_departments)
    return ReportResult(key=report.key, title=report.title, subtitle=report.description,
                        **report_header(f, resolve_period(f, ctx.time_zone, ctx.today), ctx), tables=[],
                        preparing=True)


# The ready-made reports, in the order the reports page lists them.
REPORTS: dict[str, ReportDef] = {d.key: d for d in (
    ReportDef("department_summary", "Department summary", "Calls and outcomes by department, with peak hours.",
              build_department_summary),
    ReportDef("messages_and_missed", "Messages and missed calls",
              "Messages taken and calls that hung up, and whether each was returned.", build_messages_and_missed,
              count=count_messages, stream=stream_messages),
    ReportDef("put_through", "Put through",
              "Calls put through, by person and by department, and the tries nobody answered.", build_put_through),
    ReportDef("call_detail", "Call detail", "Every call, one row each.", build_call_detail,
              stream=stream_call_detail),
    ReportDef("period_summary", "Period summary", "Calls by day, week or month, with the change on the period before.",
              build_period_summary),
    ReportDef("peak_hours", "Peak hours", "Calls by weekday and hour, on the organisation's clock.", build_peak_hours),
    ReportDef("spam_and_blocked", "Spam and blocked", "Blocked calls and likely spam, and why.", build_spam_and_blocked,
              count=count_spam),
    ReportDef("staff_dial_out", "Staff dial-out", "Outside calls staff made through Keeva, by person.",
              build_staff_dial_out, count=count_dial_out),
)}
