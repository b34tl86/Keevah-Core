"""Sign-in security policy that super-admins change at runtime (stored in system_settings)."""
import logging
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from backend.models import SystemSetting, User

log = logging.getLogger(__name__)
KEY = "security_policy"

# Failed sign-ins for one account, within lockout_minutes, that lock it until they age out.
LockoutThreshold = Annotated[int, Field(ge=3, le=50)]
LockoutMinutes = Annotated[int, Field(ge=1, le=1440)]


class SecurityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    lockout_threshold: LockoutThreshold = 10
    lockout_minutes: LockoutMinutes = 15


class SecurityPolicyUpdate(SecurityPolicy):
    """Saving replaces the whole policy, so every field is required."""

    lockout_threshold: LockoutThreshold
    lockout_minutes: LockoutMinutes


def get_policy(db: Session) -> SecurityPolicy:
    """Read on every sign-in (one primary-key lookup), so a change applies at once without a cache."""
    row = db.get(SystemSetting, KEY)
    if row is None:
        return SecurityPolicy()
    try:
        return SecurityPolicy.model_validate({**SecurityPolicy().model_dump(), **row.value})
    except ValidationError:
        log.warning("Stored security policy is invalid; using the defaults")
        return SecurityPolicy()


def save_policy(db: Session, policy: SecurityPolicy, actor: User) -> SecurityPolicy:
    """Stores the policy and returns the previous one; the caller audits and commits."""
    previous = get_policy(db)
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=policy.model_dump(), updated_by=actor.id))
    else:
        row.value = policy.model_dump()
        row.updated_by = actor.id
    return previous
