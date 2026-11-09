"""What each role may do, as data. No database access here.

The role matrix is the design's "Who sees what". Owners and Admins have every capability. Managers and Staff have
the capabilities of their role, less whatever their switches take away (effective_caps).
"""
from dataclasses import dataclass
from enum import StrEnum

from backend.models.membership import MemberRole


class Cap(StrEnum):
    DASHBOARD_VIEW = "dashboard.view"
    CALLS_VIEW = "calls.view"
    CALLS_TRANSCRIPTS = "calls.transcripts"
    CALLS_EXPORT = "calls.export"
    CALLS_MARK_RETURNED = "calls.mark_returned"
    CALLS_RESEND_EMAIL = "calls.resend_email"  # owners and admins: email a call's summary to the recipient again
    SETTINGS_VIEW = "settings.view"
    SETTINGS_RECEPTION = "settings.reception"
    SETTINGS_DEPARTMENTS = "settings.departments"
    SETTINGS_HOURS = "settings.hours"
    SETTINGS_AI_NOTICE = "settings.ai_notice"
    KNOWLEDGE_VIEW = "knowledge.view"
    KNOWLEDGE_EDIT = "knowledge.edit"
    MEMBERS_VIEW = "members.view"
    MEMBERS_MANAGE = "members.manage"
    USAGE_VIEW = "usage.view"
    SETUP_RUN = "setup.run"
    AUDIT_VIEW = "audit.view"
    DIAL_OUT_MANAGE = "dial_out.manage"  # staff dialling out: the switch, PINs and the contact list
    CALLS_TAKE_OVER = "calls.take_over"  # send a call in progress to the fallback extension from the dashboard (#16)


@dataclass(frozen=True)
class Access:
    """A membership's switches. departments None means every department."""
    can_read_transcripts: bool
    can_export: bool
    departments: frozenset[str] | None


ROLE_RANK = {MemberRole.staff: 1, MemberRole.manager: 2, MemberRole.admin: 3, MemberRole.owner: 4}

_STAFF_CAPS = frozenset({Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT,
                         Cap.CALLS_MARK_RETURNED})
_MANAGER_CAPS = _STAFF_CAPS | {Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS, Cap.CALLS_TAKE_OVER,
                               Cap.KNOWLEDGE_VIEW, Cap.KNOWLEDGE_EDIT}
ROLE_CAPS: dict[MemberRole, frozenset[Cap]] = {
    MemberRole.owner: frozenset(Cap),
    MemberRole.admin: frozenset(Cap),
    MemberRole.manager: _MANAGER_CAPS,
    MemberRole.staff: _STAFF_CAPS,
}

DEFAULT_ACCESS: dict[MemberRole, Access] = {
    MemberRole.owner: Access(True, True, None),
    MemberRole.admin: Access(True, True, None),
    MemberRole.manager: Access(True, True, None),
    MemberRole.staff: Access(True, False, None),
}

FULL_ACCESS_ROLES = frozenset({MemberRole.owner, MemberRole.admin})

# What the old three-role code sees while routes move over to capabilities.
LEGACY_ROLE = {MemberRole.owner: "admin", MemberRole.admin: "admin",
               MemberRole.manager: "viewer", MemberRole.staff: "viewer"}

# Every TenantUpdate field and the capability that changes it. None: operators only.
TENANT_FIELD_CAPS: dict[str, Cap | None] = {
    "name": None, "subdomain": None, "is_active": None, "show_server_status": None,
    "asterisk_trunk": None, "asterisk_context": None, "sip_extension": None, "sip_password": None,
    "pbx_host": Cap.SETTINGS_RECEPTION, "pbx_port": Cap.SETTINGS_RECEPTION,
    "ami_username": Cap.SETTINGS_RECEPTION, "ami_password": Cap.SETTINGS_RECEPTION,
    "ai_persona_prompt": Cap.SETTINGS_RECEPTION, "ai_voice": Cap.SETTINGS_RECEPTION,
    "receptionist_name": Cap.SETTINGS_RECEPTION, "noise_reduction": Cap.SETTINGS_RECEPTION,
    "time_zone": Cap.SETTINGS_RECEPTION, "retention_days": Cap.SETTINGS_RECEPTION,
    "ring_seconds": Cap.SETTINGS_RECEPTION, "max_call_minutes": Cap.SETTINGS_RECEPTION,
    "silence_prompt_seconds": Cap.SETTINGS_RECEPTION, "silence_hangup_seconds": Cap.SETTINGS_RECEPTION,
    "notification_email": Cap.SETTINGS_RECEPTION, "email_trigger": Cap.SETTINGS_RECEPTION,
    "email_include_transcript": Cap.SETTINGS_RECEPTION,
    "ai_notice_template": Cap.SETTINGS_AI_NOTICE, "ai_notice_enabled": Cap.SETTINGS_AI_NOTICE,
    "opening_hours": Cap.SETTINGS_HOURS,
    "ai_fallback_extension": Cap.SETTINGS_DEPARTMENTS, "department_extensions": Cap.SETTINGS_DEPARTMENTS,
    "department_options": Cap.SETTINGS_DEPARTMENTS, "staff_directory": Cap.SETTINGS_DEPARTMENTS,
    "dial_out_enabled": Cap.DIAL_OUT_MANAGE, "outside_line_prefix": Cap.DIAL_OUT_MANAGE,
    "allow_live_transfer": Cap.SETTINGS_DEPARTMENTS,
}

NO_DEPARTMENTS = "Choose at least one department, or All departments"


def normalise_access(role: MemberRole, access: Access) -> Access:
    """The access a membership may be saved with: full for Owners and Admins; for the rest, no empty department list."""
    if role in FULL_ACCESS_ROLES:
        return Access(True, True, None)
    if access.departments is not None and not access.departments:
        raise ValueError(NO_DEPARTMENTS)
    return access


def effective_caps(role: MemberRole, access: Access) -> frozenset[Cap]:
    caps = ROLE_CAPS[role]
    if role in FULL_ACCESS_ROLES:
        return caps
    if not access.can_read_transcripts:
        caps = caps - {Cap.CALLS_TRANSCRIPTS}
    if not access.can_export:
        caps = caps - {Cap.CALLS_EXPORT}
    if access.departments is not None:
        caps = caps - {Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS}
    return caps


def can_grant(actor: MemberRole | None, role: MemberRole) -> bool:
    """You can give your own role or a lower one, and only Owners and Admins give any. None: an operator."""
    if actor is None:
        return True
    return actor in FULL_ACCESS_ROLES and ROLE_RANK[role] <= ROLE_RANK[actor]


def can_manage(actor: MemberRole | None, target: MemberRole) -> bool:
    """Whoever you could grant the role to."""
    return can_grant(actor, target)
