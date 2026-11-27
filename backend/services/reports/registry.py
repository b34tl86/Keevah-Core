"""What a report is built with, and which reports there are."""
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from backend.schemas.reports import ReportRequest, ReportResult
from backend.services.reports.call_detail import build_call_detail, stream_call_detail
from backend.services.reports.department_summary import build_department_summary
from backend.services.reports.messages import build_messages_and_missed, count_messages, stream_messages
from backend.services.reports.put_through import build_put_through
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
)}
