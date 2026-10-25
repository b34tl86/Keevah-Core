from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.models import UserRole
from backend.schemas.common import STRICT_INPUT, LowerEmail, Name, Phone

Role = Annotated[UserRole, Field(strict=False)]
Password = Annotated[str, Field(max_length=256)]  # checked against the live password rules in the router


class UserCreate(BaseModel):
    model_config = STRICT_INPUT

    email: LowerEmail
    password: Password
    full_name: Name
    role: Role
    tenant_id: int | None = None
    phone: Phone = None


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
