from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)

from backend.schemas.branding import BrandingOut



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


class MembershipSummary(BaseModel):
    """An organisation the person can use now, and their role there."""
    tenant_id: int
    tenant_name: str
    role: str  # a built-in's key, or "custom"
    role_name: str
    time_zone: str
    extension: str | None  # their own phone there, for Take call


class ActiveOrganisation(BaseModel):
    """The organisation in use, with what the person may do there. The dashboard decides every menu, page and
    button from `capabilities`, never from the role."""
    tenant_id: int
    tenant_name: str
    role: str | None  # a built-in's key, or "custom"; None: an operator who named an organisation
    role_name: str | None
    time_zone: str
    extension: str | None  # their own phone here, for Take call; None for operators
    capabilities: list[str]  # sorted Cap values
    departments: list[str] | None  # sorted; None: every department
    appointments_enabled: bool  # the organisation's switch; operators see it too, so the dashboard can hide Appointments
    branding: BrandingOut | None = None  # None: not allowed, or nothing set


class MeResponse(BaseModel):
    id: int
    email: str
    full_name: str
    phone: str | None
    is_super_admin: bool
    memberships: list[MembershipSummary]  # usable ones, by organisation name; [] for operators
    active: ActiveOrganisation | None  # the one asked for when usable, else the first; None for operators naming none
    time_zone: str  # the active organisation's: dates and times on the dashboard are shown in this zone; else the
    # operator's own, else UTC
    own_time_zone: str | None = None  # an operator's own zone as saved in My account; None for members or when unset
    # DEPRECATED (removed with the legacy role): "super_admin", or the active role as the old three-role code saw it
    # ("admin" for Owners and Admins, "viewer" for Managers and Staff); and the active organisation's id and name.
    role: str
    tenant_id: int | None
    tenant_name: str | None
