"""What each role may do, as data. No database access here.

A role is a row in the roles table (models/role.py): the five built-ins, the same for every organisation, and each
organisation's own. What a person may do is their role's capabilities and any extras given to them alone
(PERSON_GRANTABLE), less whatever their switches take away (effective_caps). Owners and Admins are "full access":
every capability, and their switches never apply. The Owner is special in two more ways: only Owners (and operators)
make Owners, and an organisation always keeps one (services/memberships.py owner_guard).

Who may give which role is a subset rule (can_grant): nobody gives a role with a capability they don't hold.
"""
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import StrEnum

from backend.models.membership import MemberRole


class Cap(StrEnum):
    DASHBOARD_VIEW = "dashboard.view"
    CALLS_VIEW = "calls.view"
    CALLS_TRANSCRIPTS = "calls.transcripts"
    CALLS_EXPORT = "calls.export"
    CALLS_MARK_RETURNED = "calls.mark_returned"
    CALLS_RESEND_EMAIL = "calls.resend_email"  # email a call's summary to the recipient again
    CALLS_TAKE_OVER = "calls.take_over"  # send a call in progress to the fallback extension from the dashboard (#16)
    CALLS_TAKE = "calls.take"  # take a call in progress to your own extension (#17)
    CALLS_MEETINGS = "calls.meetings"  # start a meeting from a live call (#57)
    CALLS_MEETINGS_OUTSIDE = "calls.meetings_outside"  # bring an outside number into a meeting (#57)
    RECORDINGS_LISTEN = "recordings.listen"  # play a call's recording (#32)
    RECORDINGS_DOWNLOAD = "recordings.download"  # save a recording to the computer
    RECORDINGS_DELETE = "recordings.delete"  # delete a call's recording
    RECORDINGS_MANAGE = "recordings.manage"  # turn recording on and set how long it is kept
    SETTINGS_VIEW = "settings.view"
    SETTINGS_RECEPTION = "settings.reception"
    SETTINGS_DEPARTMENTS = "settings.departments"
    SETTINGS_STAFF = "settings.staff"  # the staff list, without PINs
    SETTINGS_SHARING = "settings.sharing"  # who on the staff list a call can be emailed to (tenants.staff_share_mode)
    SETTINGS_HOURS = "settings.hours"
    SETTINGS_AI_NOTICE = "settings.ai_notice"
    KNOWLEDGE_VIEW = "knowledge.view"
    KNOWLEDGE_EDIT = "knowledge.edit"
    MEMBERS_VIEW = "members.view"
    MEMBERS_INVITE = "members.invite"
    MEMBERS_CHANGE_ROLE = "members.change_role"
    ROLES_MANAGE = "roles.manage"
    USAGE_VIEW = "usage.view"
    REPORTS_VIEW = "reports.view"  # the ready-made reports (#49)
    REPORTS_EXPORT = "reports.export"  # and downloading them; the "can export" switch takes it away
    REPORTS_SCHEDULE = "reports.schedule"  # a saved template emailed on a schedule; the "can export" switch takes it away
    REPORTS_BUILD = "reports.build"  # save a report and its filters as a template
    REPORTS_SHARE = "reports.share"  # share templates with roles and departments, and manage shared ones
    SETUP_RUN = "setup.run"
    AUDIT_VIEW = "audit.view"
    DIAL_OUT_MANAGE = "dial_out.manage"  # staff dialling out: the switch, PINs and caller settings (contacts: CONTACTS_*)
    APPOINTMENTS_MANAGE = "appointments.manage"  # booking on calls: connected calendars, appointment types and hours
    APPOINTMENTS_VIEW = "appointments.view"  # the bookings list, and the appointments shown on a call (#60)
    CALLS_BLOCK = "calls.block"  # block and unblock callers, and keep the allow list (#35)
    INTEGRATIONS_MANAGE = "integrations.manage"  # webhooks and API tokens for other systems (#40)
    CALLER_DATA = "callers.data_requests"  # find, export and erase one caller's data (#37), in every department
    CONTACTS_VIEW = "contacts.view"  # the contact list (#61)
    CONTACTS_EDIT = "contacts.edit"  # add and edit contacts, and accept or dismiss name suggestions
    CONTACTS_DELETE = "contacts.delete"  # delete and merge contacts: a merge deletes one
    BRANDING_MANAGE = "branding.manage"  # the organisation's colour, logos and email footer (#22)
    GUIDE_VIEW = "guide.view"  # the About Keevah page
    GUIDE_ASK = "guide.ask"  # Ask for help: questions answered from the manuals by Gemini


@dataclass(frozen=True)
class CapInfo:
    group: str
    label: str
    explanation: str


# The Roles page's list, in its order: every capability, its group and a line saying what it allows. Platform work
# (organisations, AI models, the email server, backups, AI cost, system health) is for operators and isn't a
# capability, so it never appears here.
CAP_GROUPS = ("Dashboard", "Live calls", "Call logs", "Messages", "Knowledge", "Contacts", "Reception", "People",
              "Reports", "Integrations", "Privacy", "Help")
CAP_INFO: dict[Cap, CapInfo] = {
    Cap.DASHBOARD_VIEW: CapInfo("Dashboard", "View the dashboard",
                                "See today's numbers and the calls in progress."),
    Cap.CALLS_TAKE: CapInfo("Live calls", "Take a call to their own phone",
                            "Ring their own extension and take over a call from Keeva."),
    Cap.CALLS_TAKE_OVER: CapInfo("Live calls", "Send a call to the fallback",
                                 "Send a call in progress to the organisation's fallback extension."),
    Cap.CALLS_MEETINGS: CapInfo("Live calls", "Start meetings",
                                "Bring colleagues into a call in progress and talk it over together."),
    Cap.CALLS_MEETINGS_OUTSIDE: CapInfo("Live calls", "Add outside numbers to meetings",
                                        "Dial an outside number into a meeting."),
    Cap.CALLS_VIEW: CapInfo("Call logs", "View call logs and messages",
                            "See past calls, their summaries and the messages callers left."),
    Cap.CALLS_TRANSCRIPTS: CapInfo("Call logs", "Read transcripts", "Read word for word what was said on each call."),
    Cap.CALLS_EXPORT: CapInfo("Call logs", "Export call logs", "Download calls as a spreadsheet (CSV)."),
    Cap.CALLS_RESEND_EMAIL: CapInfo("Call logs", "Email and share calls",
                                    "Send a call's summary again, or email a call to members and to staff-directory "
                                    "people, whose names and email addresses it shows."),
    Cap.CALLS_BLOCK: CapInfo("Call logs", "Block callers",
                             "Block a number from the call log, unblock it, and keep numbers that are never blocked."),
    Cap.RECORDINGS_LISTEN: CapInfo("Call logs", "Listen to recordings", "Play recorded calls."),
    Cap.RECORDINGS_DOWNLOAD: CapInfo("Call logs", "Download recordings", "Save recorded calls to this computer."),
    Cap.RECORDINGS_DELETE: CapInfo("Call logs", "Delete recordings", "Delete a recorded call."),
    Cap.RECORDINGS_MANAGE: CapInfo("Reception", "Manage recording settings",
                                   "Turn call recording on and choose how long it is kept."),
    Cap.CALLS_MARK_RETURNED: CapInfo("Messages", "Mark messages as returned",
                                     "Tick off a message once the caller has been called back."),
    Cap.KNOWLEDGE_VIEW: CapInfo("Knowledge", "View knowledge", "See what the receptionist knows and ask it questions."),
    Cap.KNOWLEDGE_EDIT: CapInfo("Knowledge", "Add and edit knowledge", "Upload documents, add links and write notes."),
    Cap.CONTACTS_VIEW: CapInfo("Contacts", "View contacts", "See the organisation's contacts and their numbers."),
    Cap.CONTACTS_EDIT: CapInfo("Contacts", "Add and edit contacts",
                               "Add contacts, change them, and accept or dismiss suggested names."),
    Cap.CONTACTS_DELETE: CapInfo("Contacts", "Merge and delete contacts",
                                 "Delete contacts, and merge two contacts into one."),
    Cap.GUIDE_VIEW: CapInfo("Help", "About Keevah",
                            "Open the About Keevah page: how to get started, what Keevah can do and what's new."),
    Cap.GUIDE_ASK: CapInfo("Help", "Ask for help",
                           "Ask questions about using Keevah and get answers from its manuals. Questions are sent "
                           "to Google's Gemini. Includes About Keevah."),
    Cap.SETTINGS_VIEW: CapInfo("Reception", "Open settings",
                               "See the organisation's settings. Changing them needs the permissions below."),
    Cap.SETTINGS_RECEPTION: CapInfo("Reception", "Edit reception settings",
                                    "Name, voice, greeting, waiting audio, call timing, email summaries, retention "
                                    "and the phone system."),
    Cap.SETTINGS_AI_NOTICE: CapInfo("Reception", "Edit the AI notice",
                                    "What callers hear first about talking to an AI."),
    Cap.SETTINGS_DEPARTMENTS: CapInfo("Reception", "Edit departments",
                                      "Departments, the staff directory, the fallback extension and live transfers."),
    Cap.SETTINGS_STAFF: CapInfo("Reception", "Manage staff directory",
                                "See and edit the staff list (names, extensions, departments and email addresses). "
                                "Not dial-out PINs."),
    Cap.SETTINGS_SHARING: CapInfo("Reception", "Manage who calls can be emailed to",
                                  "Choose whether calls can be emailed to people on the staff directory, and to which "
                                  "of them."),
    Cap.SETTINGS_HOURS: CapInfo("Reception", "Edit opening hours", "When staff take transferred calls."),
    Cap.DIAL_OUT_MANAGE: CapInfo("Reception", "Manage dialling out",
                                 "The dial-out switch, the outside-line prefix, staff PINs and caller settings."),
    Cap.APPOINTMENTS_MANAGE: CapInfo("Reception", "Manage appointments",
                                     "Connect calendars and choose what callers can book, and when."),
    Cap.APPOINTMENTS_VIEW: CapInfo("Reception", "View appointments",
                                   "See the bookings list, and the appointments booked on a call."),
    Cap.BRANDING_MANAGE: CapInfo("Reception", "Manage branding",
                                 "The organisation's colour, logos and email footer, once a super admin allows branding."),
    Cap.SETUP_RUN: CapInfo("Reception", "Run setup", "The setup checklist and test calls."),
    Cap.MEMBERS_VIEW: CapInfo("People", "View people", "See who uses Keevah here and their roles."),
    Cap.MEMBERS_INVITE: CapInfo("People", "Invite people", "Invite someone, with a role they could give."),
    Cap.MEMBERS_CHANGE_ROLE: CapInfo("People", "Change people's roles",
                                     "Change someone's role, access and extension, switch them off or remove them."),
    Cap.ROLES_MANAGE: CapInfo("People", "Manage roles and permissions",
                              "Create, change and delete this organisation's roles."),
    Cap.REPORTS_VIEW: CapInfo("Reports", "View reports",
                              "Open the ready-made reports on calls, messages and departments."),
    Cap.REPORTS_EXPORT: CapInfo("Reports", "Download reports", "Download reports as PDF, Excel or CSV."),
    Cap.REPORTS_BUILD: CapInfo("Reports", "Build and save reports",
                               "Save a report and its filters as a template, and copy templates shared with them."),
    Cap.REPORTS_SHARE: CapInfo("Reports", "Share report templates",
                               "Share templates with roles and departments, and change or delete any shared template."),
    Cap.REPORTS_SCHEDULE: CapInfo("Reports", "Schedule reports", "Have a saved report emailed on a schedule."),
    Cap.USAGE_VIEW: CapInfo("Reports", "View usage", "Minutes and calls used each month."),
    Cap.AUDIT_VIEW: CapInfo("Reports", "View the audit log", "Who did what, and when."),
    Cap.INTEGRATIONS_MANAGE: CapInfo("Integrations", "Manage webhooks and API tokens",
                                     "Send call events to other systems and let them read calls and messages."),
    Cap.CALLER_DATA: CapInfo("Privacy", "Handle caller data requests",
                             "Find, export and erase everything about one caller, across every department."),
}


@dataclass(frozen=True)
class Access:
    """A membership's switches. departments None means every department. extra_caps: what this one person
    holds beyond their role (PERSON_GRANTABLE only)."""
    can_read_transcripts: bool
    can_export: bool
    departments: frozenset[str] | None
    extra_caps: frozenset[Cap] = frozenset()


# What an admin may give one person without changing their role (#60, #61). Nothing else can be an extra.
PERSON_GRANTABLE: tuple[Cap, ...] = (Cap.CONTACTS_VIEW, Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE, Cap.APPOINTMENTS_VIEW,
                                     Cap.APPOINTMENTS_MANAGE, Cap.BRANDING_MANAGE, Cap.SETTINGS_STAFF, Cap.SETTINGS_SHARING, Cap.GUIDE_VIEW,
                                     Cap.GUIDE_ASK, Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE,
                                     Cap.CALLS_RESEND_EMAIL)


def with_implied(caps: Iterable[Cap]) -> frozenset[Cap]:
    """`caps` plus what they need to be any use: adding or deleting contacts always comes with seeing them, managing appointments comes with the bookings list, and anyone
    who edits departments can always open the staff list (the staff directory is part of that page's work)."""
    caps = frozenset(caps)
    if caps & {Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE}:
        caps |= {Cap.CONTACTS_VIEW}
    if Cap.APPOINTMENTS_MANAGE in caps:
        caps |= {Cap.APPOINTMENTS_VIEW}
    if Cap.GUIDE_ASK in caps:
        caps |= {Cap.GUIDE_VIEW}
    if Cap.CALLS_MEETINGS_OUTSIDE in caps:
        caps |= {Cap.CALLS_MEETINGS}
    if Cap.SETTINGS_DEPARTMENTS in caps:
        caps |= {Cap.SETTINGS_STAFF}
    return caps


@dataclass(frozen=True)
class RoleSpec:
    """What the rules need to know of a role row: services/roles.py spec() makes one."""
    id: int | None
    key: str | None  # the built-ins' key; None for an organisation's own role
    name: str
    caps: frozenset[Cap]

    @property
    def full_access(self) -> bool:
        return self.key in FULL_ACCESS_KEYS

    @property
    def is_owner(self) -> bool:
        return self.key == MemberRole.owner.value

    @property
    def label(self) -> str:
        """What audit lines record as the actor's role: the built-in's key, or a custom role's name."""
        return self.key or self.name


@dataclass(frozen=True)
class BuiltinRole:
    name: str
    description: str
    caps: frozenset[Cap]
    defaults: Access  # a new person's switches
    mirror: MemberRole  # memberships.role, kept for older readers during the switch to role rows


_STAFF_CAPS = frozenset({Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT,
                         Cap.CALLS_MARK_RETURNED,
                         Cap.GUIDE_VIEW, Cap.GUIDE_ASK})
_RECEPTIONIST_CAPS = frozenset({Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_MARK_RETURNED,
                                Cap.CALLS_TAKE_OVER, Cap.CALLS_TAKE,
                                Cap.CALLS_MEETINGS,
                                Cap.CALLS_BLOCK,  # they see the spam first (#35)
                                Cap.CONTACTS_VIEW,  # the front desk looks callers up; viewing only, no edit or delete (#61)
                                Cap.APPOINTMENTS_VIEW,  # the bookings list, never the booking settings (#60)
                                Cap.GUIDE_VIEW, Cap.GUIDE_ASK})
_MANAGER_CAPS = _STAFF_CAPS | {Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF, Cap.SETTINGS_HOURS,
                               Cap.CALLS_TAKE_OVER,
                               Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE,
                               Cap.CALLS_TAKE, Cap.KNOWLEDGE_VIEW, Cap.KNOWLEDGE_EDIT, Cap.CALLS_BLOCK,
                               Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT, Cap.REPORTS_BUILD, Cap.REPORTS_SCHEDULE}

# In the order roles are offered, highest first.
BUILTIN_ROLES: dict[str, BuiltinRole] = {
    "owner": BuiltinRole("Owner", "Everything, including other owners", frozenset(Cap), Access(True, True, None),
                         MemberRole.owner),
    "admin": BuiltinRole("Admin", "Everything except managing owners", frozenset(Cap), Access(True, True, None),
                         MemberRole.admin),
    "manager": BuiltinRole("Manager", "Calls, departments, opening hours and knowledge", _MANAGER_CAPS,
                           Access(True, True, None), MemberRole.manager),
    "receptionist": BuiltinRole("Receptionist", "Live calls, call logs and messages; takes calls to their own phone",
                                _RECEPTIONIST_CAPS, Access(True, False, None), MemberRole.staff),
    "staff": BuiltinRole("Staff", "Calls and messages, read only", _STAFF_CAPS, Access(True, False, None),
                         MemberRole.staff),
}
ROLE_CAPS: dict[str, frozenset[Cap]] = {key: role.caps for key, role in BUILTIN_ROLES.items()}
FULL_ACCESS_KEYS = frozenset({"owner", "admin"})
CUSTOM_DEFAULTS = Access(True, True, None)  # a custom role's caps already say what it may do; switches only narrow

# What the old three-role code sees while routes move over to capabilities (/auth/me's deprecated role).
LEGACY_ROLE = {MemberRole.owner: "admin", MemberRole.admin: "admin",
               MemberRole.manager: "viewer", MemberRole.staff: "viewer"}

# Every TenantUpdate field and the capability that changes it. None: operators only.
# A tuple: any one of them will do.
TENANT_FIELD_CAPS: dict[str, Cap | tuple[Cap, ...] | None] = {
    "name": None, "subdomain": None, "is_active": None, "show_server_status": None, "appointments_enabled": None,
    "branding_allowed": None,
    "asterisk_trunk": None, "asterisk_context": None, "sip_extension": None, "sip_password": None,
    "pbx_host": Cap.SETTINGS_RECEPTION, "pbx_port": Cap.SETTINGS_RECEPTION,
    "ami_username": Cap.SETTINGS_RECEPTION, "ami_password": Cap.SETTINGS_RECEPTION,
    "ai_persona_prompt": Cap.SETTINGS_RECEPTION, "ai_voice": Cap.SETTINGS_RECEPTION,
    "receptionist_name": Cap.SETTINGS_RECEPTION, "noise_reduction": Cap.SETTINGS_RECEPTION,
    "english_summaries": Cap.SETTINGS_RECEPTION,
    "time_zone": Cap.SETTINGS_RECEPTION, "retention_days": Cap.SETTINGS_RECEPTION,
    "activity_view_days": Cap.SETTINGS_RECEPTION,
    "ring_seconds": Cap.SETTINGS_RECEPTION, "max_call_minutes": Cap.SETTINGS_RECEPTION,
    "silence_prompt_seconds": Cap.SETTINGS_RECEPTION, "silence_hangup_seconds": Cap.SETTINGS_RECEPTION,
    "wait_amber_seconds": Cap.SETTINGS_RECEPTION, "wait_red_seconds": Cap.SETTINGS_RECEPTION,
    "notification_email": Cap.SETTINGS_RECEPTION, "email_trigger": Cap.SETTINGS_RECEPTION,
    "email_include_transcript": Cap.SETTINGS_RECEPTION,
    "report_attachment_domains": Cap.SETTINGS_RECEPTION,  # T19: same permission as the email summaries
    "ai_notice_template": Cap.SETTINGS_AI_NOTICE, "ai_notice_enabled": Cap.SETTINGS_AI_NOTICE,
    "opening_hours": Cap.SETTINGS_HOURS,
    "ai_fallback_extension": Cap.SETTINGS_DEPARTMENTS, "department_extensions": Cap.SETTINGS_DEPARTMENTS,
    "department_options": Cap.SETTINGS_DEPARTMENTS, "staff_directory": (Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF),
    "staff_extension_length": Cap.SETTINGS_DEPARTMENTS, "staff_strip_prefixes": Cap.SETTINGS_DEPARTMENTS,
    "staff_match_caller_name": Cap.SETTINGS_DEPARTMENTS,
    "stop_department_notes": Cap.SETTINGS_DEPARTMENTS,  # a department's notes address from before #74
    # Who on the staff list a call can be emailed to: its own capability, never the staff list's, so whoever edits the
    # list can't also widen where it sends calls.
    "staff_share_mode": Cap.SETTINGS_SHARING,
    "staff_transcripts": Cap.SETTINGS_SHARING,  # turning it on also needs calls.transcripts (routers/tenants.py)
    "dial_out_enabled": Cap.DIAL_OUT_MANAGE, "outside_line_prefix": Cap.DIAL_OUT_MANAGE,
    "allow_live_transfer": Cap.SETTINGS_DEPARTMENTS,
    "waiting_audio": Cap.SETTINGS_RECEPTION,  # each department's own too: it's what callers hear, not routing
    "frustration_detection": Cap.SETTINGS_RECEPTION, "frustration_action": Cap.SETTINGS_RECEPTION,
    "press_zero_enabled": Cap.SETTINGS_DEPARTMENTS,
    "after_hours_press_zero_department": Cap.SETTINGS_DEPARTMENTS,
    "return_calls_enabled": Cap.SETTINGS_RECEPTION, "return_calls_window_hours": Cap.SETTINGS_RECEPTION,
    "meetings_enabled": Cap.SETTINGS_RECEPTION, "meetings_max_people": Cap.SETTINGS_RECEPTION,
    "meetings_notes_minutes": Cap.SETTINGS_RECEPTION,
    "call_recording_enabled": Cap.RECORDINGS_MANAGE, "call_recording_keep_days": Cap.RECORDINGS_MANAGE,
    "call_recording_excluded_departments": Cap.RECORDINGS_MANAGE, "call_recording_in_backups": Cap.RECORDINGS_MANAGE,
}

NO_DEPARTMENTS = "Choose at least one department, or All departments"


def parse_caps(values) -> frozenset[Cap]:
    """Stored capability names as Caps. A name this version doesn't know is dropped, never an error."""
    known = {c.value for c in Cap}
    return frozenset(Cap(v) for v in values or () if isinstance(v, str) and v in known)


def default_access(role: RoleSpec) -> Access:
    builtin = BUILTIN_ROLES.get(role.key or "")
    return builtin.defaults if builtin else CUSTOM_DEFAULTS


def normalise_access(role: RoleSpec, access: Access) -> Access:
    """The access a membership may be saved with: full for Owners and Admins; for the rest, no empty department list,
    and extras with what they imply. Owners and Admins hold everything already, so they keep no extras."""
    if role.full_access:
        return Access(True, True, None)
    if access.departments is not None and not access.departments:
        raise ValueError(NO_DEPARTMENTS)
    return replace(access, extra_caps=with_implied(access.extra_caps))


def effective_caps(role: RoleSpec, access: Access) -> frozenset[Cap]:
    """The role's capabilities and the person's extras, less what their switches take away. The switches never touch
    the extras: none of PERSON_GRANTABLE is one they narrow. Only PERSON_GRANTABLE ever joins, whatever is stored."""
    if role.full_access:
        return role.caps
    caps = with_implied(role.caps | (access.extra_caps & frozenset(PERSON_GRANTABLE)))
    if not access.can_read_transcripts:
        caps = caps - {Cap.CALLS_TRANSCRIPTS}
    if not access.can_export:
        caps = caps - {Cap.CALLS_EXPORT, Cap.REPORTS_EXPORT, Cap.REPORTS_SCHEDULE}
    if access.departments is not None:  # caller data requests span every department
        caps = caps - {Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS, Cap.CALLER_DATA}
        if Cap.SETTINGS_STAFF not in access.extra_caps:  # the role's, like departments; a person's own stays
            caps = caps - {Cap.SETTINGS_STAFF}
    return caps


def can_grant(actor: RoleSpec | None, actor_caps: frozenset[Cap], role: RoleSpec) -> bool:
    """Whether someone may give `role`: every capability in it is one they hold (actor_caps, after their switches),
    and the Owner role only from an Owner. None: an operator, who may give any."""
    if actor is None:
        return True
    if role.is_owner and not actor.is_owner:
        return False
    return role.caps <= actor_caps


def can_manage(actor: RoleSpec | None, actor_caps: frozenset[Cap], target: RoleSpec) -> bool:
    """Whether someone may change a person who has `target`: whoever could give them that role."""
    return can_grant(actor, actor_caps, target)


def legacy_role(role: RoleSpec) -> str:
    """What the old three-role code sees (LEGACY_ROLE): Owners and Admins as "admin", everyone else as "viewer"."""
    return "admin" if role.full_access else "viewer"
