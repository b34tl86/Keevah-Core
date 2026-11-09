"""Sign-in security policy that super-admins change at runtime (stored in system_settings).

Lockout, password rules and how long sign-ins last. Each applies from the next sign-in or password set.
"""
import logging
from datetime import timedelta
from typing import Annotated

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from backend.models import Membership, Role, SystemSetting, User
from backend.permissions import FULL_ACCESS_KEYS
from backend.services.auth_service import validate_password_strength
from backend.services.errors import field_error

log = logging.getLogger(__name__)
KEY = "security_policy"

# Failed sign-ins for one account, within lockout_minutes, that lock it until they age out.
LockoutThreshold = Annotated[int, Field(ge=3, le=50)]
LockoutMinutes = Annotated[int, Field(ge=1, le=1440)]
PasswordMinLength = Annotated[int, Field(ge=8, le=64)]
AccessMinutes = Annotated[int, Field(ge=5, le=240)]  # one sign-in token; refreshed quietly while the app is open
SessionDays = Annotated[int, Field(ge=1, le=90)]     # how long a device stays signed in without a new sign-in


class SecurityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    lockout_threshold: LockoutThreshold = 10
    lockout_minutes: LockoutMinutes = 15
    password_min_length: PasswordMinLength = 12
    password_require_mix: bool = True  # upper and lower case, a digit and a symbol
    access_minutes: AccessMinutes = 15
    session_days: SessionDays = 7
    require_two_step_for_admins: bool = False  # operators, Owners and Admins must use an authenticator app

    @property
    def access_ttl(self) -> timedelta:
        return timedelta(minutes=self.access_minutes)

    @property
    def session_ttl(self) -> timedelta:
        return timedelta(days=self.session_days)


class SecurityPolicyUpdate(SecurityPolicy):
    """Saving replaces the whole policy, so every field is required."""

    lockout_threshold: LockoutThreshold
    lockout_minutes: LockoutMinutes
    password_min_length: PasswordMinLength
    password_require_mix: bool
    access_minutes: AccessMinutes
    session_days: SessionDays
    require_two_step_for_admins: bool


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


def requires_two_step(db: Session, policy: SecurityPolicy, user: User) -> bool:
    """Whether this person must use two-step sign-in under the policy: operators, and anyone who is an Owner or an
    Admin (switched on) in any organisation."""
    if not policy.require_two_step_for_admins:
        return False
    if user.is_super_admin:
        return True
    from backend.services import roles

    return bool(db.scalar(select(exists().where(
        Membership.user_id == user.id, Membership.is_active.is_(True),
        Membership.id.in_(select(Membership.id).outerjoin(Role, Role.id == Membership.role_id)
                          .where(roles.key_is(*FULL_ACCESS_KEYS)))))))


def require_strong_password(db: Session, password: str, field: str = "password") -> None:
    """Refuse a password the current rules don't allow, as a 422 on `field` so the form shows it there."""
    policy = get_policy(db)
    try:
        validate_password_strength(password, policy.password_min_length, policy.password_require_mix)
    except ValueError as exc:
        raise field_error(field, str(exc), status.HTTP_422_UNPROCESSABLE_CONTENT) from None
