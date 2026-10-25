from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(max_length=256)  # checked against the live password rules in the router

    @model_validator(mode="after")
    def _different(self) -> "ChangePasswordRequest":
        if self.new_password == self.current_password:
            raise ValueError("The new password must be different from the current one")
        return self


class SessionOut(BaseModel):
    id: str  # a one-way digest of the session id: lets the UI key rows without exposing the real id
    created_at: datetime
    last_used_at: datetime
    current: bool
    device: str | None  # "Chrome on macOS"; None for sessions started before devices were recorded
    ip: str | None


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    message: str = "Login successful"


class MeResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    tenant_id: int | None
    tenant_name: str | None
    time_zone: str  # dates and times on the dashboard are shown in this zone
    phone: str | None
