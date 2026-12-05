"""Platform-wide defaults that operators set for new organisations (stored in system_settings)."""
import logging

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from backend.models import SystemSetting, User

log = logging.getLogger(__name__)
KEY = "platform_defaults"


class PlatformDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    appointments_enabled: bool = True  # whether a new organisation starts with Appointments (#60)


def get(db: Session) -> PlatformDefaults:
    row = db.get(SystemSetting, KEY)
    if row is None:
        return PlatformDefaults()
    if not isinstance(row.value, dict):
        log.warning("Stored platform defaults are not an object; using the built-in ones")
        return PlatformDefaults()
    try:
        return PlatformDefaults.model_validate({**PlatformDefaults().model_dump(), **row.value})
    except ValidationError:
        log.warning("Stored platform defaults are invalid; using the built-in ones")
        return PlatformDefaults()


def save(db: Session, value: PlatformDefaults, actor: User) -> PlatformDefaults:
    """Stores the defaults and returns the previous ones; the caller audits and commits."""
    previous = get(db)
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=value.model_dump(), updated_by=actor.id))
    else:
        row.value = value.model_dump()
        row.updated_by = actor.id
    return previous
