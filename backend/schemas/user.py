from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.models import UserRole
from backend.schemas.common import STRICT_INPUT, Name

Role = Annotated[UserRole, Field(strict=False)]
Password = Annotated[str, Field(max_length=256)]  # checked against the live password rules in the router


class UserCreate(BaseModel):
    model_config = STRICT_INPUT

    email: EmailStr
    password: Password
    full_name: Name
    role: Role
    tenant_id: int | None = None

    @field_validator("email")
    @classmethod
    def _lower_email(cls, v: str) -> str:
        return v.strip().lower()


class UserUpdate(BaseModel):
    model_config = STRICT_INPUT

    full_name: Name | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: Password | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int | None
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None
