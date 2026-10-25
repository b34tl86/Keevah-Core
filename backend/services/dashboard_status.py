"""Server status for the dashboard.

The super admin sees the whole platform with details. An organisation's staff (when its switch is on) see only
what their calls depend on, scoped to them: the shared services as a plain state, and their own AI problems and
summary emails. Never other organisations', the database, the disk, addresses, ports or model names.
Gemini is never called from here: that check uses quota and stays a button on System health.
"""
import time
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import Tenant
from backend.services import system_status
from backend.services.system_status import Check, Status

ASTERISK_TTL_SECONDS = 60  # the dashboard refreshes every minute; the manager login runs at most that often
_asterisk_cache: dict[str, object] = {}


class StatusItem(BaseModel):
    name: str
    label: str
    status: Status
    detail: str | None  # None: client staff see the state only


class StatusPanel(BaseModel):
    checked_at: datetime
    items: list[StatusItem]


def reset_asterisk_cache() -> None:
    _asterisk_cache.clear()


async def _asterisk_cached() -> list[Check]:
    if _asterisk_cache and time.monotonic() - _asterisk_cache["at"] < ASTERISK_TTL_SECONDS:  # type: ignore[operator]
        return _asterisk_cache["value"]  # type: ignore[return-value]
    value = await system_status.check_asterisk()
    _asterisk_cache.update(at=time.monotonic(), value=value)
    return value


# Client staff read these shared services in plain words (the super admin keeps the technical names).
PLAIN_LABELS = {"asterisk_ami": "Phone exchange"}


def _item(check: Check, *, detail: bool = True, label: str | None = None) -> StatusItem:
    return StatusItem(name=check.name, label=label or check.label, status=check.status,
                      detail=check.detail if detail else None)


async def platform_status(db: Session) -> StatusPanel:
    checks = await system_status.local_checks(db) + await _asterisk_cached()
    return StatusPanel(checked_at=utcnow(), items=[_item(c) for c in checks])


async def organisation_status(db: Session, tenant: Tenant) -> StatusPanel:
    shared = [await system_status.check_telephony(), *await _asterisk_cached()]
    own = [system_status.check_ai_problems(db, tenant.id), system_status.check_email(db, tenant)]
    items = [_item(c, detail=False, label=PLAIN_LABELS.get(c.name)) for c in shared] + [_item(c) for c in own]
    return StatusPanel(checked_at=utcnow(), items=items)
