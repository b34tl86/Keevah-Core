from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.schemas.common import STRICT_INPUT, DepartmentKey, Extension, Hostname, Name, Port, Subdomain

Prompt = Annotated[str, StringConstraints(min_length=1, max_length=20000)]
AmiUser = Annotated[str, StringConstraints(min_length=1, max_length=100)]
AmiSecret = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Departments = Annotated[dict[DepartmentKey, Extension], Field(max_length=50)]


class TenantCreate(BaseModel):
    model_config = STRICT_INPUT

    name: Name
    subdomain: Subdomain
    pbx_host: Hostname
    pbx_port: Port = 5038
    ami_username: AmiUser
    ami_password: AmiSecret
    ai_persona_prompt: Prompt
    ai_fallback_extension: Extension
    department_extensions: Departments = Field(default_factory=dict)


class TenantUpdate(BaseModel):
    """Partial update. Admins may only send the PBX/AI fields (enforced in the router)."""

    model_config = STRICT_INPUT

    name: Name | None = None
    subdomain: Subdomain | None = None
    is_active: bool | None = None
    pbx_host: Hostname | None = None
    pbx_port: Port | None = None
    ami_username: AmiUser | None = None
    ami_password: AmiSecret | None = None
    ai_persona_prompt: Prompt | None = None
    ai_fallback_extension: Extension | None = None
    department_extensions: Departments | None = None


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
    ai_fallback_extension: str
    department_extensions: dict[str, str]
    is_active: bool
    created_at: datetime
