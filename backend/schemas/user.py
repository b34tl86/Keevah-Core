"""Accounts (logins) as operators see them on /api/users, and the invite accept page's input. People in an
organisation (role, access, invites) are schemas/member.py's."""
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.common import STRICT_INPUT, LowerEmail, Name, Phone

Password = Annotated[str, Field(max_length=256)]  # checked against the live password rules in the router


class AccountOut(BaseModel):
    """One login across the platform, with how many organisations it belongs to (in any state)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    phone: str | None
    is_super_admin: bool
    is_active: bool  # the login itself: off, it's signed out of every organisation
    two_step_enabled: bool
    created_at: datetime
    last_login_at: datetime | None
    organisations: int = 0


class OperatorCreate(BaseModel):
    """A new super admin. Members join organisations through the members routes instead."""
    model_config = STRICT_INPUT

    email: LowerEmail
    full_name: Name
    password: Password
    phone: Phone = None


class AccountUpdate(BaseModel):
    """A partial change to a login: send only what changes."""
    model_config = STRICT_INPUT

    full_name: Name | None = None
    email: LowerEmail | None = None
    phone: Phone = None  # null or "" clears it
    password: Password | None = None
    is_active: bool | None = None


class InviteToken(BaseModel):
    """The token from an invite link, for the preview."""
    model_config = STRICT_INPUT

    token: str = Field(min_length=1, max_length=200)


class InviteAccept(BaseModel):
    """From the public accept page: the token from the link, and a password only for a new account."""
    model_config = STRICT_INPUT

    token: str = Field(min_length=1, max_length=200)
    password: Password | None = None  # a new account's; checked against the live password rules
