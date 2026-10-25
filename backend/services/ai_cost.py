"""What the AI costs per minute and per call, entered by a super admin on the System page.

Rates have a start month, so a new rate applies from the month it is saved and earlier months keep the rate
they were estimated at. Stored in SystemSetting("ai_cost_rates"); the figures are an estimate, not a bill.
"""
import logging
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from backend.models import SystemSetting, User
from backend.services import local_time

log = logging.getLogger(__name__)
KEY = "ai_cost_rates"
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Rate = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]


class Period(BaseModel):
    from_month: Month
    per_minute: Rate
    per_call: Rate


class CostRates(BaseModel):
    currency: Currency = "USD"
    periods: list[Period] = []


class CostRatesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Currency
    per_minute: Rate
    per_call: Rate


def get_rates(db: Session) -> CostRates:
    row = db.get(SystemSetting, KEY)
    if row is None:
        return CostRates()
    try:
        rates = CostRates.model_validate(row.value)
    except ValidationError:
        log.warning("Stored AI cost rates are invalid; showing none")
        return CostRates()
    return CostRates(currency=rates.currency, periods=sorted(rates.periods, key=lambda p: p.from_month))


def save_rates(db: Session, currency: str, per_minute: float, per_call: float, actor: User) -> CostRates:
    """Add or replace the period starting this month; earlier periods stay as they were. Caller commits."""
    month = local_time._now().strftime("%Y-%m")
    periods = [p for p in get_rates(db).periods if p.from_month != month]
    periods.append(Period(from_month=month, per_minute=per_minute, per_call=per_call))
    rates = CostRates(currency=currency, periods=sorted(periods, key=lambda p: p.from_month))
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=rates.model_dump(), updated_by=actor.id))
    else:
        row.value = rates.model_dump()
        row.updated_by = actor.id
    return rates


def rate_for(rates: CostRates, month: str) -> Period | None:
    """The rate in force in `month` (YYYY-MM): the latest period starting on or before it."""
    found = None
    for period in sorted(rates.periods, key=lambda p: p.from_month):
        if period.from_month <= month:
            found = period
    return found


def estimate(minutes: int, calls: int, period: Period | None) -> float | None:
    if period is None:
        return None
    return round(minutes * period.per_minute + calls * period.per_call, 2)
