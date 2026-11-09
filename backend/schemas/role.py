"""Roles and permissions (routers/roles.py): the capability list and an organisation's roles."""
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from backend.schemas.common import STRICT_INPUT

RoleName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
RoleDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
CapNames = Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=60)]


class PermissionOut(BaseModel):
    key: str
    label: str
    explanation: str


class PermissionGroupOut(BaseModel):
    label: str
    permissions: list[PermissionOut]


class RoleDefaults(BaseModel):
    """A new person's switches with this role."""
    can_read_transcripts: bool
    can_export: bool


class RoleOut(BaseModel):
    id: int
    key: str | None  # the built-ins' key
    name: str
    description: str
    caps: list[str]
    is_builtin: bool
    full_access: bool  # Owners and Admins: the switches don't apply
    member_count: int  # people with it in this organisation, invites included
    defaults: RoleDefaults
    can_assign: bool  # the person asking may give it (it holds nothing they don't)
    can_edit: bool  # and change or delete it: their organisation's own, holding nothing they don't


class RoleCreate(BaseModel):
    model_config = STRICT_INPUT

    name: RoleName
    description: RoleDescription = ""
    caps: CapNames


class RoleUpdate(BaseModel):
    """Partial: send only what changes."""
    model_config = STRICT_INPUT

    name: RoleName | None = None
    description: RoleDescription | None = None
    caps: CapNames | None = None
