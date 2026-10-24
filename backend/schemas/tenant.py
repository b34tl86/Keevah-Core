import unicodedata
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
)

from backend.schemas.common import (
    STRICT_INPUT,
    DepartmentKey,
    Extension,
    Hostname,
    Name,
    Port,
    Subdomain,
)
from backend.voice_catalog import VoiceName

Prompt = Annotated[str, StringConstraints(min_length=1, max_length=20000)]
AmiUser = Annotated[str, StringConstraints(min_length=1, max_length=100)]
AmiSecret = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Departments = Annotated[dict[DepartmentKey, Extension], Field(max_length=50)]
EmailTrigger = Literal["all", "action_required"]
RECEPTIONIST_NAME_MAX = 40


def receptionist_name(value: str | None) -> str | None:
    """A short plain name in any script. It goes into the AI's instructions, so no markup, digits or new lines.

    Mirrors telephony.gemini_audio_bridge._plain_name; empty means no name.
    """
    if value is None:
        return None
    if any(ch in value for ch in "\n\r\t"):
        raise ValueError("Use a name on one line.")
    name = " ".join(value.split())
    if not name:
        return None
    plain = all(ch.isalpha() or unicodedata.category(ch).startswith("M") or ch in " .'-" for ch in name)
    if len(name) > RECEPTIONIST_NAME_MAX or not name[0].isalpha() or not plain:
        raise ValueError(f"Use a plain name of up to {RECEPTIONIST_NAME_MAX} characters: letters (any language), "
                         "spaces, apostrophes, hyphens or full stops.")
    return name


class TenantCreate(BaseModel):
    model_config = STRICT_INPUT

    name: Name
    subdomain: Subdomain
    pbx_host: Hostname
    pbx_port: Port = 5038
    ami_username: AmiUser
    ami_password: AmiSecret
    ai_persona_prompt: Prompt
    ai_voice: VoiceName = "Aoede"
    receptionist_name: str | None = None
    noise_reduction: bool = True
    ai_fallback_extension: Extension
    department_extensions: Departments = Field(default_factory=dict)

    # Email notifications & SMTP
    notification_email: EmailStr | None = None
    email_trigger: EmailTrigger = "all"
    smtp_host: Hostname | None = None
    smtp_port: Port | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: EmailStr | None = None
    smtp_use_tls: bool = True

    @field_validator("receptionist_name")
    @classmethod
    def _plain_receptionist_name(cls, v: str | None) -> str | None:
        return receptionist_name(v)

    @field_validator("notification_email", "smtp_from_email", "smtp_host", "smtp_username", "smtp_password", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v


class TenantUpdate(BaseModel):
    """Partial update. Admins may only send the PBX/AI/notification fields (enforced in the router)."""

    model_config = STRICT_INPUT

    name: Name | None = None
    subdomain: Subdomain | None = None
    is_active: bool | None = None
    pbx_host: Hostname | None = None
    pbx_port: Port | None = None
    ami_username: AmiUser | None = None
    ami_password: AmiSecret | None = None
    ai_persona_prompt: Prompt | None = None
    ai_voice: VoiceName | None = None
    receptionist_name: str | None = None
    noise_reduction: bool | None = None
    ai_fallback_extension: Extension | None = None
    department_extensions: Departments | None = None

    # Email notifications & SMTP
    notification_email: EmailStr | None = None
    email_trigger: EmailTrigger | None = None
    smtp_host: Hostname | None = None
    smtp_port: Port | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: EmailStr | None = None
    smtp_use_tls: bool | None = None

    @field_validator("receptionist_name")
    @classmethod
    def _plain_receptionist_name(cls, v: str | None) -> str | None:
        return receptionist_name(v)

    @field_validator("notification_email", "smtp_from_email", "smtp_host", "smtp_username", "smtp_password", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v


SUPER_ADMIN_TENANT_FIELDS = frozenset({"name", "subdomain", "is_active"})


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    subdomain: str
    pbx_host: str
    pbx_port: int
    ami_username: str
    ai_persona_prompt: str
    ai_voice: str = "Aoede"
    receptionist_name: str | None = None
    noise_reduction: bool = True
    ai_fallback_extension: str
    department_extensions: dict[str, str]

    # Email notifications & SMTP
    notification_email: str | None = None
    email_trigger: str = "all"
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True
    has_smtp_password: bool = False

    is_active: bool
    created_at: datetime
