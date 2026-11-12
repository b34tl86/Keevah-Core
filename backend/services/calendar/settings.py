"""Settings → Appointments: appointment types, bookable hours and booking rules, one JSON document per organisation
(BookingSettings). Times are in the organisation's own time zone (Tenant.time_zone)."""
import secrets
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy.orm import Session

from backend.models import BookingSettings, CalendarConnection, Tenant
from backend.schemas.tenant import OpeningHours
from backend.services.calendar import connections

MAX_TYPES = 20
TypeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60,
                                            pattern=r"^[^\r\n<>{}\[\]`]+$")]


class AppointmentType(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,20}$")] | None = None
    name: TypeName
    minutes: Annotated[int, Field(ge=5, le=480)]
    buffer_before: Annotated[int, Field(ge=0, le=240)] = 0
    buffer_after: Annotated[int, Field(ge=0, le=240)] = 0
    calendar_id: int | None = None


class AppointmentSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    hours: OpeningHours = Field(default_factory=dict)
    days_ahead: Annotated[int, Field(ge=1, le=365)] = 30
    min_notice_minutes: Annotated[int, Field(ge=0, le=20160)] = 120
    slot_step_minutes: Literal[15, 30, 60] = 30
    types: Annotated[list[AppointmentType], Field(max_length=MAX_TYPES)] = Field(default_factory=list)

    @field_validator("hours")
    @classmethod
    def _sensible_hours(cls, hours: dict) -> dict:
        for day, periods in hours.items():
            ordered = sorted(periods)
            for opens, closes in ordered:
                if opens >= closes:
                    raise ValueError(f"{day}: {opens}–{closes} must start before it ends.")
            for (_, closes), (opens, _) in pairwise(ordered):
                if opens < closes:
                    raise ValueError(f"{day}: the periods overlap.")
        return {day: sorted(periods) for day, periods in hours.items() if periods}

    @model_validator(mode="after")
    def _unique_names(self):
        names = [t.name.casefold() for t in self.types]
        if len(names) != len(set(names)):
            raise ValueError("Give each appointment type its own name.")
        return self


class AppointmentSettingsOut(AppointmentSettingsIn):
    ready: bool
    why_not: str | None
    time_zone: str


def stored(db: Session, tenant_id: int) -> AppointmentSettingsIn:
    row = db.get(BookingSettings, tenant_id)
    try:
        return AppointmentSettingsIn.model_validate(row.value if row is not None else {})
    except ValueError:
        return AppointmentSettingsIn()


def _usable(db: Session, tenant_id: int, kind: AppointmentType) -> CalendarConnection | None:
    conn = connections.find(db, tenant_id, kind.calendar_id)
    return conn if conn is not None and conn.status == "connected" else None


def bookable_types(db: Session, tenant_id: int, value: AppointmentSettingsIn | None = None) -> list[AppointmentType]:
    """The types callers can book now: each one's calendar is connected and working, and there are bookable hours."""
    value = value or stored(db, tenant_id)
    if not value.enabled or not value.hours:
        return []
    return [t for t in value.types if t.id and _usable(db, tenant_id, t) is not None]


def readiness(db: Session, tenant_id: int, value: AppointmentSettingsIn) -> tuple[bool, str | None]:
    if not connections.listed(db, tenant_id):
        return False, "Connect a calendar first."
    if not value.types:
        return False, "Add an appointment type."
    if not any(t.calendar_id is not None for t in value.types):
        return False, "Choose which calendar each appointment type books into."
    if not value.hours:
        return False, "Set the hours when appointments can be booked."
    if not any(_usable(db, tenant_id, t) for t in value.types):
        return False, "The calendars for your appointment types need reconnecting."
    if not value.enabled:
        return False, "Booking is switched off."
    return True, None


def out(db: Session, tenant: Tenant, value: AppointmentSettingsIn | None = None) -> AppointmentSettingsOut:
    value = value or stored(db, tenant.id)
    ready, why_not = readiness(db, tenant.id, value)
    return AppointmentSettingsOut(**value.model_dump(), ready=ready, why_not=why_not,
                                  time_zone=tenant.time_zone or "UTC")


class SettingsProblem(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def save(db: Session, tenant: Tenant, body: AppointmentSettingsIn) -> AppointmentSettingsIn:
    """Checks each type's calendar is this organisation's, gives new types an id, and stores it. Caller commits."""
    for index, kind in enumerate(body.types):
        if kind.calendar_id is not None and connections.find(db, tenant.id, kind.calendar_id) is None:
            raise SettingsProblem(f"types.{index}.calendar_id", "Choose one of this organisation's calendars.")
        if kind.id is None:
            kind.id = secrets.token_hex(4)
    taken = [t.id for t in body.types]
    if len(taken) != len(set(taken)):
        raise SettingsProblem("types", "Two appointment types have the same id.")
    row = db.get(BookingSettings, tenant.id)
    value = body.model_dump()
    if row is None:
        db.add(BookingSettings(tenant_id=tenant.id, value=value))
    else:
        row.value = value
    return body
