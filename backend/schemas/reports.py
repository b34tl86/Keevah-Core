"""Reports: the filters a report is asked for with, and the one document every report comes back as.

The screen, the print view and every download render the same ReportResult, so they can't disagree.
"""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from backend.models import Disposition
from backend.schemas.report_builder import CustomDefinition, Formats, PageSetup, check_request
from backend.services.dashboard_stats import MAX_DAYS
from backend.services.reports.fields import Kind

MAX_SECONDS = 86400  # a day; the screen caps the call length filter at the same
FIRST_DAY, LAST_DAY = date(2000, 1, 1), date(2099, 12, 31)  # custom dates; the screen's URL parser keeps the same
MAX_PAGE = 1_000_000  # far past any report, and well inside SQLite's OFFSET

DepartmentFilter = Annotated[str, StringConstraints(min_length=1, max_length=64)]  # call_logs.department's length
PersonFilter = Annotated[str, StringConstraints(min_length=1, max_length=120)]  # call_logs.put_through_to's length
Seconds = Annotated[int, Field(ge=0, le=MAX_SECONDS)]
TextFilter = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
TimeOfDay = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]  # "09:00", local to the zone
MAX_NUMBERS = 5_000
LIST_TOO_LONG = f"A list can have up to {MAX_NUMBERS:,} numbers."
NEVER_DUMPED = "A list of caller numbers is never saved, queued or logged."


class ReportFilters(BaseModel):
    """What a report is about. The defaults match the screen's DEFAULT_FILTERS. Not strict: JSON sends dates as
    strings. Dates count only for a custom range."""

    model_config = ConfigDict(extra="forbid")

    range: Literal["today", "yesterday", "last_7_days", "last_30_days", "this_month", "last_month", "custom"] = \
        "last_7_days"
    date_from: date | None = None
    date_to: date | None = None
    hours: Literal["all", "business", "after"] = "all"
    departments: Annotated[list[DepartmentFilter], Field(max_length=50)] = []
    people: Annotated[list[PersonFilter], Field(max_length=50)] = []
    outcomes: list[Disposition] = []
    caller_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None
    caller_match: Literal["exact", "starts_with"] = "exact"
    callers: Literal["all", "staff", "outside"] = "all"
    include_test: bool = False
    returned: Literal["all", "returned", "not_returned"] = "all"
    min_seconds: Seconds | None = None
    max_seconds: Seconds | None = None
    needs_attention: bool = False
    flagged: bool = False
    spam: bool = False
    mask_numbers: bool = False
    tenant_id: Annotated[int, Field(ge=1)] | None = None
    caller_name: TextFilter | None = None
    caller_company: TextFilter | None = None
    caller_reference: TextFilter | None = None
    min_wait_seconds: Seconds | None = None
    max_wait_seconds: Seconds | None = None
    time_from: TimeOfDay | None = None
    time_to: TimeOfDay | None = None
    # For one run only: excluded from every dump, so it is never saved, queued or logged (design S6, EX-18).
    number_list: Annotated[list[Annotated[str, StringConstraints(max_length=64)]],
                           Field(max_length=MAX_NUMBERS, exclude=True)] = []
    period_by: Literal["day", "week", "month"] = "day"

    @field_validator("caller_number")
    @classmethod
    def _blank_number_is_none(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("caller_name", "caller_company", "caller_reference", mode="before")
    @classmethod
    def _blank_text_is_none(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("number_list", mode="before")
    @classmethod
    def _list_not_too_long(cls, value: Any) -> Any:
        if isinstance(value, list | tuple) and len(value) > MAX_NUMBERS:
            raise ValueError(LIST_TOO_LONG)
        return value

    @model_validator(mode="after")
    def _can_be_shown(self) -> "ReportFilters":
        if self.range == "custom":
            if self.date_to is None:
                raise ValueError("Choose the last day too.")
            if self.date_from is None:
                raise ValueError("Choose the first day too.")
            if self.date_to < self.date_from:
                raise ValueError("The last day can't be before the first.")
            if self.date_from < FIRST_DAY or self.date_to > LAST_DAY:
                raise ValueError(f"Choose dates from {FIRST_DAY.year} to {LAST_DAY.year}.")
            if (self.date_to - self.date_from).days + 1 > MAX_DAYS:
                raise ValueError(f"Choose at most {MAX_DAYS} days.")
        if self.min_seconds is not None and self.max_seconds is not None and self.max_seconds < self.min_seconds:
            raise ValueError("The longest can't be shorter than the shortest.")
        if (self.min_wait_seconds is not None and self.max_wait_seconds is not None
                and self.max_wait_seconds < self.min_wait_seconds):
            raise ValueError("The longest wait can't be shorter than the shortest.")
        if self.time_from is not None and self.time_to is None:
            raise ValueError("Choose the end time too.")
        if self.time_to is not None and self.time_from is None:
            raise ValueError("Choose the start time too.")
        if self.time_from is not None and self.time_from == self.time_to:
            raise ValueError("Choose a different end time.")
        return self

    @model_serializer(mode="wrap")
    def _never_dump_a_list(self, handler: SerializerFunctionWrapHandler):
        """Fails closed: a dump of a set list (a template, a job, a schedule, a log line) raises rather than drop it
        and widen the report. Code that must dump these filters clears the list first."""
        if self.number_list:
            raise ValueError(NEVER_DUMPED)
        return handler(self)


@dataclass(frozen=True)
class Period:
    """The dates a report covers and the same length just before, for comparisons. Never sent over the API.
    Datetimes are naive UTC, as stored; [start, end) and [prev_start, prev_end)."""

    range: str
    first_day: date
    last_day: date
    start: datetime
    end: datetime
    prev_start: datetime
    prev_end: datetime
    label: str  # "24 Nov 2026", "18–24 Nov 2026", "26 Oct – 24 Nov 2026", "28 Dec 2026 – 3 Jan 2027"
    to_today: bool  # the period runs through today, so the comparison stops at this time of day


class Card(BaseModel):
    key: str
    label: str
    value: int | None
    display: str
    note: str | None = None
    tone: Literal["neutral", "good", "bad"] = "neutral"


class Series(BaseModel):
    key: str
    label: str


class BarRow(BaseModel):
    label: str
    values: list[int]  # counts in the order of StackedBars.series: segment i is values[i]
    total: int


class StackedBars(BaseModel):
    title: str
    series: list[Series]
    rows: list[BarRow]


class Heatmap(BaseModel):
    title: str
    rows: list[str]
    columns: list[str]
    values: list[list[int]]


class Column(BaseModel):
    key: str
    label: str
    kind: Kind
    sortable: bool = False


class GroupBlock(BaseModel):
    """A custom table's group: its heading and rows[start:start + count]. `continued`: it began on an earlier page."""
    label: str
    start: int
    count: int
    continued: bool = False
    subtotal: dict[str, Any] | None = None


class Table(BaseModel):
    key: str
    title: str
    columns: list[Column]
    rows: list[dict[str, Any]]
    total: dict[str, Any] | None = None
    total_rows: int
    page: int
    page_size: int
    groups: list[GroupBlock] = []


class LinePoint(BaseModel):
    label: str
    value: int


class LineChart(BaseModel):
    title: str
    points: list[LinePoint]


class ReportResult(BaseModel):
    key: str
    title: str
    subtitle: str
    organisation: str
    generated_by: str
    generated_at: datetime
    time_zone: str
    period_label: str
    chips: list[str]
    cards: list[Card] = []
    bars: StackedBars | None = None
    heatmap: Heatmap | None = None
    tables: list[Table] = []
    truncated: bool = False
    preparing: bool = False  # caller numbers are still being prepared: no figures yet
    line: LineChart | None = None
    page: PageSetup = PageSetup()
    formats: Formats | None = None  # None: phase 1's formats, unchanged
    download_limit: int | None = None  # a download's row cap below the usual, when it isn't the usual


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filters: ReportFilters = ReportFilters()
    page: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 1
    page_size: Annotated[int, Field(ge=1, le=200)] = 50
    sort: Annotated[str, StringConstraints(max_length=40)] | None = None
    desc: bool = True
    definition: CustomDefinition | None = None  # the custom report's; None for every ready-made report

    @model_validator(mode="after")
    def _definition_fits(self) -> "ReportRequest":
        if self.definition is not None:
            check_request(self.filters, self.definition, self.sort)
        return self


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filters: ReportFilters
    format: Literal["pdf", "xlsx", "csv"]
    sort: Annotated[str, StringConstraints(max_length=40)] | None = None  # the order on screen, as ReportRequest
    desc: bool = True
    definition: CustomDefinition | None = None  # as ReportRequest

    @model_validator(mode="after")
    def _definition_fits(self) -> "ExportRequest":
        if self.definition is not None:
            check_request(self.filters, self.definition, self.sort)
        return self


class ExportOut(BaseModel):
    """A background download as its owner sees it."""
    id: str  # the public id
    report: str
    title: str
    format: Literal["pdf", "xlsx", "csv"]
    status: Literal["preparing", "ready", "failed", "expired"]
    rows: int
    truncated: bool
    created_at: datetime
    expires_at: datetime | None = None
    error: str | None = None


class ReportInfo(BaseModel):
    key: str
    title: str
    description: str


class DepartmentOption(BaseModel):
    key: str
    label: str


class FieldInfo(BaseModel):
    """A column the custom report builder offers (services/reports/fields.py)."""

    key: str
    label: str
    kind: Kind
    sortable: bool
    aggregate: Literal["sum", "count_true"] | None
    encrypted: bool  # a summary or action items: a table with it downloads at most fields.ENCRYPTED_ROW_LIMIT rows


class ReportCatalog(BaseModel):
    reports: list[ReportInfo]
    departments: list[DepartmentOption]
    people: list[str]
    can_export: bool
    fields: list[FieldInfo] = []  # the custom report's columns this person may choose, in the catalogue's order
