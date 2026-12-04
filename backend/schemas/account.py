"""Requests and responses for My account, two-step sign-in and password reset."""
from datetime import datetime
from typing import Literal

import re
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from backend.schemas.common import STRICT_INPUT, Extension, LowerEmail, Name, Phone

_AREA_LOCATION = re.compile(r"[A-Za-z]+(?:/[A-Za-z0-9_+-]+){1,2}")
CurrentPassword = Field(min_length=1, max_length=256)
Method = Literal["totp", "recovery_code"]


class ProfileUpdate(BaseModel):
    """Only what you may change about yourself: never your role, organisation or status."""

    model_config = STRICT_INPUT

    full_name: Name | None = None
    phone: Phone = None
    time_zone: str | None = Field(default=None, max_length=64)  # operators only; null or blank goes back to UTC

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        if value != "UTC" and (not _AREA_LOCATION.fullmatch(value) or value.split("/")[0] in ("posix", "right")):  # not "localtime", "posixrules" and the like
            raise ValueError("That isn't a time zone we know.")
        try:
            ZoneInfo(value)
        except Exception:  # unknown, or not a zone name at all
            raise ValueError("That isn't a time zone we know.") from None
        return value


class ExtensionUpdate(BaseModel):
    """Your own extension in one organisation, for Take call. null clears it."""
    model_config = STRICT_INPUT

    extension: Extension | None


class EmailChangeRequest(BaseModel):
    model_config = STRICT_INPUT

    new_email: LowerEmail
    current_password: str = CurrentPassword


class EmailChangeStarted(BaseModel):
    status: Literal["code_sent", "changed"]


class CodeOnly(BaseModel):
    model_config = STRICT_INPUT

    code: str = Field(min_length=1, max_length=32)


class SecondStep(BaseModel):
    """A code from the authenticator app (method "totp") or a recovery code."""

    model_config = STRICT_INPUT

    code: str = Field(min_length=1, max_length=32)
    method: Method = "totp"


class PasswordOnly(BaseModel):
    model_config = STRICT_INPUT

    current_password: str = CurrentPassword


class ConfirmedChange(SecondStep):
    """Turning two-step off or replacing recovery codes: your password and a current code."""

    current_password: str = CurrentPassword


class TwoStepStatusOut(BaseModel):
    enabled: bool
    enrolled_at: datetime | None
    recovery_codes_remaining: int
    required: bool  # the sign-in policy requires it for your role, so it can't be turned off


class TwoStepSetupOut(BaseModel):
    secret: str  # also typed in by hand when a QR code can't be scanned
    otpauth_uri: str


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class ResetRequest(BaseModel):
    model_config = STRICT_INPUT

    email: LowerEmail


class ResetConfirm(BaseModel):
    model_config = STRICT_INPUT

    email: LowerEmail
    code: str = Field(min_length=1, max_length=12)
    new_password: str = Field(max_length=256)  # checked against the live password rules in the router


class ActivityOut(BaseModel):
    id: int
    at: datetime
    action: str
    outcome: str
    summary: str
    ip: str | None
    device: str | None
