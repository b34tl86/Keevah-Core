"""People in an organisation: the members API (routers/members.py) and the invite accept page."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, ValidationInfo, field_validator, model_validator

from backend.permissions import PERSON_GRANTABLE
from backend.schemas.common import STRICT_INPUT, LowerEmail, Name, Phone
from backend.schemas.user import Password

DepartmentNames = list[str] | None  # None: every department
# Extra permissions for one person (permissions.PERSON_GRANTABLE); the service refuses any other name with a 422.
ExtraCaps = list[Annotated[str, StringConstraints(max_length=40)]] | None
# A built-in role by its key (owner, admin, manager, receptionist, staff). role_id names any role, custom ones too.
RoleKey = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,20}$")]
# Someone's own phone in one organisation, for Take call: digits only, as the phone system dials it.
Extension = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}$")]


class InvitePreviewOut(BaseModel):
    """What an invite link is for, shown before it's accepted. needs_password: a new account chooses one."""
    organisation: str
    email: str
    needs_password: bool


class MemberInvite(BaseModel):
    """Invite someone (by email) or, for an operator, add them directly. The switches left out take the role's
    defaults. Either an emailed invite, or a password set now for a new account. The role by role_id, or a built-in by
    its key (role)."""
    model_config = STRICT_INPUT

    email: LowerEmail
    full_name: Name
    role: RoleKey | None = None
    role_id: int | None = None
    extension: Extension | None = None
    can_read_transcripts: bool | None = None
    can_export: bool | None = None
    departments: DepartmentNames = Field(default=None, max_length=50)
    extra_caps: ExtraCaps = Field(default=None, max_length=len(PERSON_GRANTABLE))  # left out: none
    phone: Phone = None
    invite: bool = True  # before password, so the password check can see it
    password: Password | None = Field(default=None, validate_default=True)

    @field_validator("password")
    @classmethod
    def _not_with_an_invite(cls, password: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("invite", True) and password is not None:
            raise ValueError("Leave the password out when sending an invite")
        return password

    @model_validator(mode="after")
    def _a_role(self):
        if self.role is None and self.role_id is None:
            raise ValueError("Choose a role")
        return self


class MemberUpdate(BaseModel):
    """A partial change to someone's membership: send only what changes. departments null: every department."""
    model_config = STRICT_INPUT

    role: RoleKey | None = None
    role_id: int | None = None
    can_read_transcripts: bool | None = None
    can_export: bool | None = None
    departments: DepartmentNames = Field(default=None, max_length=50)
    extra_caps: ExtraCaps = Field(default=None, max_length=len(PERSON_GRANTABLE))  # the whole list; left out or null: unchanged
    extension: Extension | None = None  # null clears it
    is_active: bool | None = None


class MemberAccountUpdate(BaseModel):
    """Sign-in details, for account stewards only."""
    model_config = STRICT_INPUT

    full_name: Name | None = None
    email: LowerEmail | None = None
    phone: Phone = None  # null or "" clears it
    password: Password | None = None


class MemberOut(BaseModel):
    """One person in this organisation. Never names their other organisations: shared_account says only that there
    are some, which is why can_edit_account is false."""
    user_id: int
    tenant_id: int
    email: str
    full_name: str
    phone: str | None
    role: str  # a built-in's key, or "custom"
    role_id: int
    role_name: str
    full_access: bool  # Owners and Admins: every capability, and the switches don't apply
    capabilities: list[str]  # what they can do here now: their role's and extras, less what switches take away
    can_read_transcripts: bool
    can_export: bool
    departments: list[str] | None
    extra_caps: list[str]  # sorted: what they hold beyond their role (none for Owners and Admins)
    extension: str | None
    is_active: bool  # switched on in this organisation
    account_active: bool  # the login itself (an operator's switch)
    two_step_enabled: bool
    invite_status: Literal["pending", "failed"] | None
    shared_account: bool
    created_at: datetime
    last_login_at: datetime | None
    can_manage: bool  # the person asking may change this member (the grant table)
    can_resend: bool  # and send their invite again
    can_edit_account: bool  # and their sign-in details (account stewards)


class FirstOwner(BaseModel):
    """A new organisation's first Owner: invited, or (with a password) added at once."""
    model_config = STRICT_INPUT

    email: LowerEmail
    full_name: Name
    invite: bool = True
    password: Password | None = Field(default=None, validate_default=True)

    @field_validator("password")
    @classmethod
    def _not_with_an_invite(cls, password: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("invite", True) and password is not None:
            raise ValueError("Leave the password out when sending an invite")
        if not info.data.get("invite", True) and password is None:
            raise ValueError("Enter a password, or send an invite instead")
        return password
