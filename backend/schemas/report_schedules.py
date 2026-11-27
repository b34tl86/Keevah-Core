"""Scheduled report emails (Project 3): what is sent to make or change a schedule, and what comes back.

Recipients are sent as membership ids only; their names and addresses always come from the user record.
"""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_RECIPIENTS = 20

# "HH:MM", 00:00 to 23:59, as backup/options.py's Clock.
Clock = Annotated[str, StringConstraints(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class ScheduleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    every: Literal["day", "week", "month"]
    at: Clock  # in the organisation's time zone
    weekday: int = Field(0, ge=0, le=6)  # 0 = Monday; used when every is week
    monthday: int = Field(1, ge=1, le=28)  # used when every is month
    delivery: Literal["link", "attachment"] = "link"
    format: Literal["pdf", "xlsx", "csv"] = "pdf"
    recipients: list[int] = Field(max_length=MAX_RECIPIENTS)  # membership ids; the service asks for at least one


class ScheduleCreate(ScheduleChange):
    template_id: int = Field(ge=1)


class RecipientOut(BaseModel):
    membership_id: int
    name: str
    email: str | None  # None for everyone but yourself, unless the asker holds members.view
    is_you: bool
    can_open: bool


class RecipientOptions(BaseModel):
    people: list[RecipientOut]
    attachments_allowed: bool
    organisation: str  # the schedule's organisation, and the zone its times are in
    time_zone: str


class RunOut(BaseModel):
    at: datetime
    status: str
    reason: str | None  # why a skipped or failed run sent nothing, as a code
    sent: int
    skipped: int
    failed: int


class ScheduleOut(BaseModel):
    id: int
    template_id: int
    template_name: str
    every: str
    at: str
    weekday: int
    monthday: int
    time_zone: str
    delivery: str
    format: str
    recipients: list[RecipientOut]
    status: str
    paused_reason: str | None
    next_run_at: datetime | None
    last_run: RunOut | None
    send_now_pending: bool


class ReportEmailOut(BaseModel):
    id: int
    organisation: str
    template_name: str
    every: str
    at: str
    weekday: int
    monthday: int
    owner_name: str
