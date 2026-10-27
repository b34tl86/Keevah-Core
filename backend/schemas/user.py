from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from backend.models import UserRole
from backend.schemas.common import STRICT_INPUT, LowerEmail, Name, Phone


def _legacy_role(role: UserRole) -> UserRole:
    """These routes make and change the old one-organisation accounts only. A member's roles live on their
    memberships, which these routes don't edit."""
    if role == UserRole.member:
        raise ValueError("Input should be 'super_admin', 'admin' or 'viewer'")
    return role


Role = Annotated[UserRole, Field(strict=False), AfterValidator(_legacy_role)]
Password = Annotated[str, Field(max_length=256)]  # checked against the live password rules in the router


class UserCreate(BaseModel):
    """Either a password set now, or `invite`: an emailed link with which they choose their own."""
    model_config = STRICT_INPUT

    email: LowerEmail
    invite: bool = False  # before password, so the password check can see it
    password: Password | None = Field(default=None, validate_default=True)
    full_name: Name
    role: Role
    tenant_id: int | None = None
    phone: Phone = None

    @field_validator("password")
    @classmethod
    def _password_or_invite(cls, password: str | None, info: ValidationInfo) -> str | None:
        invite = info.data.get("invite", False)
        if invite and password is not None:
            raise ValueError("Leave the password out when sending an invite")
        if not invite and password is None:
            raise ValueError("Enter a password, or send an invite instead")
        return password


class UserUpdate(BaseModel):
    model_config = STRICT_INPUT

    full_name: Name | None = None
    email: LowerEmail | None = None
    phone: Phone = None  # null or "" clears it
    role: Role | None = None
    is_active: bool | None = None
    password: Password | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int | None
    email: str
    full_name: str
    phone: str | None
    role: UserRole
    is_active: bool
    two_step_enabled: bool
    created_at: datetime
    last_login_at: datetime | None
    # "failed": the invite didn't reach them (the email couldn't be sent, or their address changed): send it again
    invite_status: Literal["pending", "failed"] | None


class InviteAccept(BaseModel):
    """From the public Set your password page: the token from the link, and the password they chose."""
    model_config = STRICT_INPUT

    token: str = Field(min_length=1, max_length=200)
    password: Password  # checked against the live password rules in the router
