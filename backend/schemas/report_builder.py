"""A custom report's definition: which catalogue fields it shows, how it groups, sorts and lays them out. Every choice is
a key or an enum, never free text a writer could run, and it never carries filters or an organisation."""
from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.services.reports.fields import FIELDS, HOUR_GROUP_DAYS, MAX_COLUMNS, MAX_LABEL

if TYPE_CHECKING:
    from backend.schemas.reports import ReportFilters

GroupBy = Literal["none", "hour", "day", "week", "month", "department", "person", "caller", "outcome"]
DATE_GROUPS = ("hour", "day", "week", "month")
Layout = Literal["table", "summary", "chart_and_table"]
ChartStyle = Literal["bars", "line"]
Orientation = Literal["portrait", "landscape"]
Paper = Literal["a4", "letter"]
DateFormat = Literal["d mmm yyyy", "dd/mm/yyyy", "yyyy-mm-dd"]
# "m:ss" is the app's rule (duration_text: m:ss, then h:mm:ss from an hour); "h:mm:ss" always shows hours (0:03:42);
# "seconds" is a whole number.
DurationFormat = Literal["m:ss", "h:mm:ss", "seconds"]

UNKNOWN_FIELD = "There's no column called that."
ONCE = "Each column can be added once."
NEEDS_GROUP = "Choose what to group by for a summary or a chart."
LINE_NEEDS_DATES = "A line chart needs grouping by hour, day, week or month."
SORT_BY_A_COLUMN = "Sort by one of the report's columns."
HOURS_TOO_LONG = f"Group by hour works for up to {HOUR_GROUP_DAYS} days. Choose fewer days or group by day."
LABEL_TOO_LONG = f"Use {MAX_LABEL} characters or fewer."
LABEL_CONTROL = "Take the control characters out of the column name."


def has_control_characters(value: str) -> bool:
    """Control and format characters, and the line and paragraph separators (U+2028, U+2029 break lines too). Format
    characters include zero-width joiners and bidi marks, so an emoji sequence or an LRM is refused too."""
    return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in value)


class ColumnChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str  # a FIELDS key
    label: str | None = None  # None: the field's own label

    @field_validator("field")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in FIELDS:
            raise ValueError(UNKNOWN_FIELD)
        return value

    @field_validator("label")
    @classmethod
    def _plain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > MAX_LABEL:
            raise ValueError(LABEL_TOO_LONG)
        if has_control_characters(value):
            raise ValueError(LABEL_CONTROL)
        return value


def _sortable_column(columns: list[ColumnChoice], sort: str) -> bool:
    return any(c.field == sort for c in columns) and FIELDS[sort].sortable


class CustomDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    columns: Annotated[list[ColumnChoice], Field(min_length=1, max_length=MAX_COLUMNS)]
    group_by: GroupBy = "none"
    sort: str | None = None  # one of the columns' fields, sortable; None: newest first
    desc: bool = True
    layout: Layout = "table"
    chart: ChartStyle = "bars"
    orientation: Orientation = "landscape"
    paper: Paper = "a4"
    date_format: DateFormat = "d mmm yyyy"
    duration_format: DurationFormat = "m:ss"

    @field_validator("columns")
    @classmethod
    def _each_once(cls, value: list[ColumnChoice]) -> list[ColumnChoice]:
        if len({c.field for c in value}) != len(value):
            raise ValueError(ONCE)
        return value

    @model_validator(mode="after")
    def _consistent(self) -> CustomDefinition:
        if self.layout != "table" and self.group_by == "none":
            raise ValueError(NEEDS_GROUP)
        if self.layout == "chart_and_table" and self.chart == "line" and self.group_by not in DATE_GROUPS:
            raise ValueError(LINE_NEEDS_DATES)
        if self.sort is not None and not _sortable_column(self.columns, self.sort):
            raise ValueError(SORT_BY_A_COLUMN)
        return self

    def has_encrypted(self) -> bool:
        return any(FIELDS[c.field].encrypted for c in self.columns)


class PageSetup(BaseModel):
    orientation: Orientation = "landscape"
    paper: Paper = "a4"


class Formats(BaseModel):
    date: DateFormat
    duration: DurationFormat


def check_request(filters: ReportFilters, definition: CustomDefinition, sort: str | None) -> None:
    """What a custom definition needs of the request around it; raises ValueError. Never looks at mask_numbers: a
    masked sort is not an error, the report falls back to newest first."""
    effective = sort or definition.sort
    if effective is not None and not _sortable_column(definition.columns, effective):
        raise ValueError(SORT_BY_A_COLUMN)
    if (definition.group_by == "hour" and filters.range == "custom" and filters.date_from is not None
            and filters.date_to is not None and (filters.date_to - filters.date_from).days + 1 > HOUR_GROUP_DAYS):
        raise ValueError(HOURS_TOO_LONG)
