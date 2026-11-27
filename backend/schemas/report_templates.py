"""Saved report templates: what is sent to save, change, share and clone one, and what comes back."""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.schemas.report_builder import has_control_characters
from backend.schemas.reports import MAX_PAGE, DepartmentFilter, DepartmentOption, ReportFilters


def _clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Give the template a name.")
    if len(value) > 80:
        raise ValueError("Use 80 characters or fewer.")
    if has_control_characters(value):
        raise ValueError("Take the control characters out of the name.")
    return value


TemplateName = Annotated[str, AfterValidator(_clean_name)]


class SharesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: list[int] = []
    departments: list[DepartmentFilter] = []


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TemplateName
    report_key: Annotated[str, Field(max_length=40)]
    filters: ReportFilters = ReportFilters()
    sort: Annotated[str, Field(max_length=40)] | None = None
    desc: bool = True
    shares: SharesIn = SharesIn()


class TemplateChange(BaseModel):
    """Only the fields sent change."""

    model_config = ConfigDict(extra="forbid")

    version: Annotated[int, Field(ge=1)]
    name: TemplateName | None = None
    filters: ReportFilters | None = None
    sort: Annotated[str, Field(max_length=40)] | None = None
    desc: bool | None = None


class TemplateClone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TemplateName


class ShareOption(BaseModel):
    id: int
    name: str


class ShareOptions(BaseModel):
    roles: list[ShareOption]
    departments: list[DepartmentOption]


class SharesOut(BaseModel):
    roles: list[int]
    departments: list[str]


class TemplateSummary(BaseModel):
    id: int
    name: str
    report_key: str
    report_title: str
    owner_name: str
    is_owner: bool
    can_manage: bool
    shared_with: list[str]  # role names and department labels, sorted; [] is private
    tenant_id: int | None
    updated_at: datetime


class TemplateOut(TemplateSummary):
    version: int
    filters: ReportFilters | None
    sort: str | None
    desc: bool
    problem: str | None
    shares: SharesOut | None
    has_other_shares: bool = False  # shared with roles or departments a department-limited manager can't choose


class TemplateList(BaseModel):
    mine: list[TemplateSummary]
    shared: list[TemplateSummary]
    share_options: ShareOptions | None
    can_build: bool


class DateOverride(BaseModel):
    """Only the period of a run: what a link in a report email names. Open to anyone who can open the template."""

    model_config = ConfigDict(extra="forbid")

    range: Literal["today", "yesterday", "last_7_days", "last_30_days", "this_month", "last_month", "custom"]
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def _is_a_period(self) -> "DateOverride":
        ReportFilters(range=self.range, date_from=self.date_from, date_to=self.date_to)  # the same date rules
        return self


class TemplateRun(BaseModel):
    """Running a saved template. `filters` are an unsaved change, for people who may change the template."""

    model_config = ConfigDict(extra="forbid")

    filters: ReportFilters | None = None
    dates: DateOverride | None = None  # a different period, for anyone who can open it; nothing else changes
    page: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 1
    page_size: Annotated[int, Field(ge=1, le=200)] = 50
    sort: Annotated[str, StringConstraints(max_length=40)] | None = None
    desc: bool = True

    @model_validator(mode="after")
    def _one_kind_of_change(self) -> "TemplateRun":
        if self.filters is not None and self.dates is not None:
            raise ValueError("Send either filters or dates, not both.")
        return self


class TemplateExport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["pdf", "xlsx", "csv"]
    sort: Annotated[str, StringConstraints(max_length=40)] | None = None
    desc: bool = True
