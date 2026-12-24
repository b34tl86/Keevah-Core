import re
import unicodedata
from datetime import datetime
from itertools import pairwise
from typing import Annotated, Literal, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    AfterValidator,
    BeforeValidator,
    model_serializer,
    field_validator,
)

from backend.schemas.common import (
    STRICT_INPUT,
    DepartmentKey,
    Extension,
    Hostname,
    Name,
    Port,
    StaffName,
    Subdomain,
)
from backend.schemas.member import FirstOwner
from backend.schemas.waiting_audio import WaitingAudioSettings
from backend.voice_catalog import VoiceName

Prompt = Annotated[str, StringConstraints(min_length=1, max_length=20000)]
AmiUser = Annotated[str, StringConstraints(min_length=1, max_length=100)]
AmiSecret = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Departments = Annotated[dict[DepartmentKey, Extension], Field(max_length=50)]
WEEKDAY = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Period = Annotated[list[ClockTime], Field(min_length=2, max_length=2)]  # [opens, closes]
OpeningHours = dict[WEEKDAY, Annotated[list[Period], Field(max_length=3)]]
DepartmentHoursMode = Literal["office", "always", "custom"]
AfterHoursReasons = Annotated[str, StringConstraints(max_length=200)]
BackupNumber = Annotated[str, StringConstraints(pattern=r"^[0-9+*#() -]{2,32}$")]


class DepartmentOptions(BaseModel):
    """How one department takes a transfer. Cross-field rules are checked in the router, with plain messages."""
    model_config = STRICT_INPUT

    transfer: Literal["cold", "warm"] = "warm"
    ring: Literal["department", "fallback"] = "department"  # whose phone rings: its own extension, or the fallback
    hours_mode: DepartmentHoursMode = "office"
    opening_hours: OpeningHours | None = None
    after_hours_reasons: AfterHoursReasons | None = None
    backup_number: BackupNumber | None = None
    # Call notes moved to each person on the staff directory (#74): Send notes is theirs, not the department's.

    @field_validator("after_hours_reasons", "backup_number", mode="before")
    @classmethod
    def _blank_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_serializer(mode="plain")
    def _serialize(self) -> dict:
        out: dict = {"transfer": self.transfer, "ring": self.ring}
        if self.hours_mode != "office":
            out["hours_mode"] = self.hours_mode
        if self.opening_hours is not None:
            out["opening_hours"] = self.opening_hours
        if self.after_hours_reasons is not None:
            out["after_hours_reasons"] = self.after_hours_reasons
        if self.backup_number is not None:
            out["backup_number"] = self.backup_number
        return out


class DepartmentOptionsOut(BaseModel):
    """A department's options as the API shows them; what's stored may hold more (services/transfer_notes.py)."""
    transfer: Literal["cold", "warm"] = "warm"
    ring: Literal["department", "fallback"] = "department"
    hours_mode: DepartmentHoursMode = "office"
    opening_hours: OpeningHours | None = None
    after_hours_reasons: str | None = None
    backup_number: str | None = None

    @model_serializer(mode="plain")
    def _serialize(self) -> dict:
        out: dict = {"transfer": self.transfer, "ring": self.ring}
        if self.hours_mode != "office":
            out["hours_mode"] = self.hours_mode
        if self.opening_hours is not None:
            out["opening_hours"] = self.opening_hours
        if self.after_hours_reasons is not None:
            out["after_hours_reasons"] = self.after_hours_reasons
        if self.backup_number is not None:
            out["backup_number"] = self.backup_number
        return out


class NotesToSort(BaseModel):
    """A department's notes address from before #74 that matches nobody on the staff directory: it still gets the
    department's notes until an admin gives that address to someone on the staff directory, or stops it."""
    department: str
    email: str
    send_notes: Literal["always", "ask", "never"]


DepartmentOptionsMap = Annotated[dict[DepartmentKey, DepartmentOptions], Field(max_length=50)]


def department_options_problem(options: dict, departments: dict, fallback: str = "") -> str | None:
    """Why these options can't be saved with these departments, in plain words; None when they can."""
    for name, option in options.items():
        if name not in departments:
            return f"There's no department called {name}."
        if option.get("ring") == "fallback" and not (fallback or "").strip():
            return "Set a fallback extension before sending a department's calls there."
        if option.get("hours_mode") == "custom":
            hours = option.get("opening_hours")
            if not isinstance(hours, dict) or not any(hours.values()):
                return f"Add at least one opening-hours period for {name} when using custom hours."
    return None


STAFF_EMAIL_MAX = 254
SendNotes = Literal["never", "always", "ask"]


def _tidy_staff_email(value: object) -> object:
    """An address as people type it: trimmed, blank the same as none, and not longer than an address can be."""
    if isinstance(value, str):
        value = value.strip() or None
        if value is not None and len(value) > STAFF_EMAIL_MAX:
            raise ValueError(f"Use up to {STAFF_EMAIL_MAX} characters.")
    return value


class StaffMember(BaseModel):
    """One person callers can ask for by name."""
    model_config = STRICT_INPUT

    name: StaffName
    extension: Extension
    department: DepartmentKey | None = None
    email: Annotated[EmailStr | None, BeforeValidator(_tidy_staff_email)] = None
    # Their call notes (#74): never, after every call put through to them or their department, or when asked.
    send_notes: SendNotes = "never"


STAFF_MAX = 200
StaffDirectory = Annotated[list[StaffMember], Field(max_length=STAFF_MAX)]
# Staff recognition (issue #28): the extension length a longer caller ID is read by (its last digits), and digits a
# PBX may put before an extension. Digits only: the dashboard strips spaces, dashes and + before sending them.
StaffExtensionLength = Annotated[int, Field(ge=2, le=10)]
StaffPrefixes = Annotated[list[Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}$")]], Field(max_length=10)]


class StaffEntry(BaseModel):
    """One saved person, as the API shows them."""
    name: str
    extension: str
    department: str | None = None
    email: str | None = None
    send_notes: str = "never"

    @field_validator("send_notes", mode="before")
    @classmethod
    def _as_it_acts(cls, v: object) -> str:
        return v if v in ("never", "always", "ask") else "never"


def staff_directory_problem(staff: list[dict], departments: dict[str, str]) -> str | None:
    """Why this staff list can't be saved with these departments, in plain words; None when it can."""
    seen: set[str] = set()
    emails: dict[str, str] = {}
    for person in staff:
        key = person["name"].casefold()
        if key in seen:
            return f"There's already someone called {person['name']}."
        seen.add(key)
        if email := person.get("email"):
            if (other := emails.get(email.casefold())) is not None:
                return f"{email} is already used by {other}."
            emails[email.casefold()] = person["name"]
        if person["department"] is not None and person["department"] not in departments:
            return f"There's no department called {person['department']}."
    return None


def staff_notes_problem(staff: list[dict], options: dict) -> str | None:
    """Why these people's Send notes can't be saved with these department options (#74); None when they can. Always
    and Ask need the person's own email; Ask can't be on a cold transfer, where nobody is asked."""
    for person in staff:
        send = person.get("send_notes") or "never"
        if send != "never" and not person.get("email"):
            return f"Add an email for {person['name']} before sending them call notes."
        option = options.get(person.get("department")) if person.get("department") else None
        if send == "ask" and isinstance(option, dict) and option.get("transfer") == "cold":
            return (f"{person['name']} can't be asked about notes: {person['department'].replace('_', ' ')} puts "
                    "calls straight through, so nobody is asked. Choose Always or Never.")
    return None


EmailTrigger =Literal["all", "action_required"]
# Who on the staff directory a call can be emailed to (models/tenant.py staff_share_mode).
StaffShareMode = Literal["off", "domains", "anyone"]
STAFF_SHARE_MODES: tuple[str, ...] = get_args(StaffShareMode)


def share_mode(value: object) -> str:
    """The mode as it acts: anything the API never writes (a hand-edited database) offers nobody, so it reads "off"."""
    return value if isinstance(value, str) and value in STAFF_SHARE_MODES else "off"
# What Keeva does when she notices a frustrated caller (issue #42): offer a person, or put them through at once.
FrustrationAction = Literal["offer", "transfer"]
RECEPTIONIST_NAME_MAX = 40
# How long call history is kept. At least a week, so a slip of the keyboard cannot wipe it all.
RetentionDays = Annotated[int, Field(ge=7, le=3650)]
# How long records of who opened calls are kept: a month, three months, six months, a year, or null for always.
ActivityViewDays = Literal[30, 90, 180, 365]
# Call handling. Bounds keep a caller from ringing forever or being cut off mid-sentence.
RingSeconds = Annotated[int, Field(ge=10, le=120)]
MaxCallMinutes = Annotated[int, Field(ge=2, le=120)]
SilencePromptSeconds = Annotated[int, Field(ge=5, le=120)]
SilenceHangupSeconds = Annotated[int, Field(ge=10, le=300)]
WaitAmberSeconds = Annotated[int, Field(ge=5, le=600)]
WaitRedSeconds = Annotated[int, Field(ge=10, le=1200)]


def _outside_line_prefix(value: str) -> str:
    if not (len(value) <= 4 and value.isascii() and (value == "" or value.isdigit())):
        raise ValueError("Use up to 4 digits, or leave it empty.")
    return value


# Digits the PBX needs before an outside number ("9", say). They go into a dial string, so digits only.
OutsideLinePrefix = Annotated[str, AfterValidator(_outside_line_prefix)]
# A trunk (PJSIP endpoint) or route (dialplan context) name on Keevah's Asterisk. It goes into AMI headers and
# dial strings, so letters, digits and _ . - only; blank clears it.
WiringName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.\-]{1,64}$")]
# Written into Asterisk's pjsip.conf as password=..., where ";" starts a comment and a space or a line break would
# end the value: printable ASCII without either.
SipSecret = Annotated[str, StringConstraints(pattern=r"^[!-:<-~]{1,128}$")]
# The AI notice's wording. Its rules (one line, placeholders, what it must say, 240 characters as spoken) need the
# organisation, so they are checked in the router with plain messages; this only caps what is read.
NoticeTemplate = Annotated[str, StringConstraints(max_length=2000)]


DOMAIN_RE = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
BAD_DOMAIN = "Enter domains like example.com, one per line."


def tidy_domains(value: object) -> object:
    """Allowed attachment domains: each trimmed, a leading @ dropped, lower-cased, no repeats (order kept). Anything
    that isn't a plain domain (wildcards, addresses, spaces, control characters) is refused."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(BAD_DOMAIN)
    tidy = [v.strip().removeprefix("@").lower() for v in value]
    if not all(DOMAIN_RE.fullmatch(d) for d in tidy):
        raise ValueError(BAD_DOMAIN)
    return list(dict.fromkeys(tidy))


def valid_time_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Choose a time zone from the list, e.g. Asia/Dubai.") from None
    return value


def valid_opening_hours(hours: dict | None) -> dict | None:
    """Each day's periods must open before they close and must not overlap (HH:MM sorts as text)."""
    for day, periods in (hours or {}).items():
        ordered = sorted(periods)
        for opens, closes in ordered:
            if opens >= closes:
                raise ValueError(f"{day}: {opens}–{closes} must open before it closes.")
        for (_, closes), (opens, _) in pairwise(ordered):
            if opens < closes:
                raise ValueError(f"{day}: opening periods overlap.")
    return hours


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
    english_summaries: bool = True
    time_zone: str = "UTC"
    opening_hours: OpeningHours | None = None
    retention_days: RetentionDays | None = None
    activity_view_days: ActivityViewDays | None = 365
    ring_seconds: RingSeconds = 25
    max_call_minutes: MaxCallMinutes = 30
    appointments_enabled: bool | None = None  # None: the platform default (operators only)
    silence_prompt_seconds: SilencePromptSeconds = 15
    silence_hangup_seconds: SilenceHangupSeconds = 30
    wait_amber_seconds: WaitAmberSeconds = 30
    wait_red_seconds: WaitRedSeconds = 60
    ai_fallback_extension: Extension
    department_extensions: Departments = Field(default_factory=dict)

    # Who gets this organisation's call summaries. The email server is a platform setting (System page).
    notification_email: EmailStr | None = None
    email_trigger: EmailTrigger = "all"
    email_include_transcript: bool = False

    # The first Owner: invited (or, with a password, added at once). Without one the organisation starts with no
    # Owner, and the Organisations list says it needs one.
    owner: FirstOwner | None = None

    @field_validator("receptionist_name")
    @classmethod
    def _plain_receptionist_name(cls, v: str | None) -> str | None:
        return receptionist_name(v)

    @field_validator("time_zone")
    @classmethod
    def _real_time_zone(cls, v: str | None) -> str | None:
        return None if v is None else valid_time_zone(v)

    @field_validator("opening_hours")
    @classmethod
    def _sensible_hours(cls, v: dict | None) -> dict | None:
        return valid_opening_hours(v)

    @field_validator("notification_email", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v


ReturnCallWindow = Literal[24, 48, 72]  # hours a missed outbound call can be returned within (#58)
MeetingPeople = Annotated[int, Field(ge=3, le=10)]  # most people in one meeting (#57)
RecordingKeepDays = Literal[30, 90, 180, 365] | None  # how long a call recording is kept; null: until deleted (#32)


def _notes_minutes(value: int) -> int:
    if value != 0 and not 10 <= value <= 60:
        raise ValueError("Use 10 to 60 minutes, or 0 for until the meeting ends.")
    return value


# Longest Keeva takes notes in a meeting, in minutes (#57); 0: until the meeting ends (a safety limit of four hours).
MeetingNotesMinutes = Annotated[int, AfterValidator(_notes_minutes)]


class TenantUpdate(BaseModel):
    """Partial update. Admins may only send the PBX/AI/notification fields (enforced in the router)."""

    model_config = STRICT_INPUT

    name: Name | None = None
    subdomain: Subdomain | None = None
    is_active: bool | None = None
    show_server_status: bool | None = None
    appointments_enabled: bool | None = None
    branding_allowed: bool | None = None
    pbx_host: Hostname | None = None
    pbx_port: Port | None = None
    ami_username: AmiUser | None = None
    ami_password: AmiSecret | None = None
    ai_persona_prompt: Prompt | None = None
    ai_voice: VoiceName | None = None
    receptionist_name: str | None = None
    ai_notice_template: NoticeTemplate | None = None  # null or "" means the default wording
    ai_notice_enabled: bool | None = None  # off is a compliance decision for the organisation; see the column
    noise_reduction: bool | None = None
    english_summaries: bool | None = None
    time_zone: str | None = None
    opening_hours: OpeningHours | None = None
    retention_days: RetentionDays | None = None
    activity_view_days: ActivityViewDays | None = None
    ring_seconds: RingSeconds | None = None
    max_call_minutes: MaxCallMinutes | None = None
    silence_prompt_seconds: SilencePromptSeconds | None = None
    silence_hangup_seconds: SilenceHangupSeconds | None = None
    wait_amber_seconds: WaitAmberSeconds | None = None
    wait_red_seconds: WaitRedSeconds | None = None
    ai_fallback_extension: Extension | None = None
    department_extensions: Departments | None = None
    department_options: DepartmentOptionsMap | None = None
    staff_directory: StaffDirectory | None = None
    # Departments whose notes address from before #74 should stop getting notes (Settings → Departments).
    stop_department_notes: Annotated[list[DepartmentKey], Field(max_length=50)] | None = None
    staff_extension_length: StaffExtensionLength | None = None  # null: the caller ID must be the extension itself
    staff_strip_prefixes: StaffPrefixes | None = None
    staff_match_caller_name: bool | None = None
    staff_share_mode: StaffShareMode | None = None  # settings.sharing; audited on its own
    staff_transcripts: bool | None = None  # settings.sharing, and calls.transcripts to turn on; audited on its own
    dial_out_enabled: bool | None = None
    allow_live_transfer: bool | None = None
    return_calls_enabled: bool | None = None
    return_calls_window_hours: ReturnCallWindow | None = None
    meetings_enabled: bool | None = None
    meetings_max_people: MeetingPeople | None = None
    meetings_notes_minutes: MeetingNotesMinutes | None = None
    # Call recording (#32); recordings.manage. keep_days null: kept until deleted.
    call_recording_enabled: bool | None = None
    call_recording_keep_days: RecordingKeepDays = None
    call_recording_excluded_departments: list[str] | None = Field(None, max_length=50)
    call_recording_in_backups: bool | None = None
    frustration_detection: bool | None = None
    frustration_action: FrustrationAction | None = None
    press_zero_enabled: bool | None = None
    after_hours_press_zero_department: DepartmentKey | None = None
    outside_line_prefix: OutsideLinePrefix | None = None
    # What callers hear while they wait (Settings -> Waiting audio, and each department's own); null: the hold tone.
    waiting_audio: WaitingAudioSettings | None = None

    # Who gets this organisation's call summaries. The email server is a platform setting (System page).
    notification_email: EmailStr | None = None
    email_trigger: EmailTrigger | None = None
    email_include_transcript: bool | None = None
    # Domains that may receive a scheduled report as a file; empty: links only. Same permission as the fields above.
    report_attachment_domains: list[str] | None = Field(None, max_length=20)

    # Phone wiring on Keevah's Asterisk (super admin only).
    asterisk_trunk: WiringName | None = None
    asterisk_context: WiringName | None = None
    sip_extension: Extension | None = None  # the AI receptionist's extension on the PBX; "" removes it
    sip_password: SipSecret | None = None  # its SIP password; leave out to keep the saved one

    @field_validator("report_attachment_domains", mode="before")
    @classmethod
    def _tidy_domains(cls, v: object) -> object:
        return tidy_domains(v)

    @field_validator("receptionist_name")
    @classmethod
    def _plain_receptionist_name(cls, v: str | None) -> str | None:
        return receptionist_name(v)

    @field_validator("staff_strip_prefixes")
    @classmethod
    def _each_prefix_once(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else list(dict.fromkeys(v))

    @field_validator("time_zone")
    @classmethod
    def _real_time_zone(cls, v: str | None) -> str | None:
        return None if v is None else valid_time_zone(v)

    @field_validator("opening_hours")
    @classmethod
    def _sensible_hours(cls, v: dict | None) -> dict | None:
        return valid_opening_hours(v)

    @field_validator("notification_email", "asterisk_trunk", "asterisk_context", "sip_extension", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v


SUPER_ADMIN_TENANT_FIELDS = frozenset({"name", "subdomain", "is_active", "show_server_status", "appointments_enabled",
                                       "branding_allowed",
                                       "asterisk_trunk",
                                       "asterisk_context", "sip_extension", "sip_password"})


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
    ai_notice_template: str | None = None
    ai_notice_enabled: bool = True
    noise_reduction: bool = True
    english_summaries: bool = True
    time_zone: str = "UTC"
    opening_hours: dict[str, list[list[str]]] | None = None
    retention_days: int | None = None
    activity_view_days: int | None = 365
    ring_seconds: int = 25
    max_call_minutes: int = 30
    silence_prompt_seconds: int = 15
    silence_hangup_seconds: int = 30
    wait_amber_seconds: int = 30
    wait_red_seconds: int = 60
    ai_fallback_extension: str
    department_extensions: dict[str, str]
    department_options: dict[str, DepartmentOptionsOut] = Field(default_factory=dict)
    staff_directory: list[StaffEntry] = Field(default_factory=list)
    # Departments still sending notes to an address from before #74 that matches nobody (settings.view only).
    notes_to_sort: list[NotesToSort] = Field(default_factory=list)
    staff_extension_length: int | None = None
    staff_strip_prefixes: list[str] = Field(default_factory=list)
    staff_match_caller_name: bool = False
    staff_share_mode: StaffShareMode = "domains"  # who on the staff list a call can be emailed to; as it acts
    staff_transcripts: bool = False  # whether staff-directory people can be sent a call's transcript

    @field_validator("staff_share_mode", mode="before")
    @classmethod
    def _share_mode_as_it_acts(cls, v: object) -> str:
        return share_mode(v)
    dial_out_enabled: bool = False
    # Staff may send a call in progress to the fallback extension from the dashboard (issue #16).
    allow_live_transfer: bool = False
    return_calls_enabled: bool = False
    return_calls_window_hours: int = 48
    meetings_enabled: bool = False
    meetings_max_people: int = 6
    meetings_notes_minutes: int = 60
    call_recording_enabled: bool = False
    call_recording_keep_days: int | None = None
    call_recording_excluded_departments: list[str] = Field(default_factory=list)
    call_recording_in_backups: bool = True
    # Notice frustrated callers (issue #42), and what Keeva does then.
    frustration_detection: bool = True
    frustration_action: str = "offer"
    press_zero_enabled: bool = False
    after_hours_press_zero_department: str | None = None
    outside_line_prefix: str = ""
    waiting_audio: dict | None = None  # backend/schemas/waiting_audio.py WaitingAudioSettings; null: the hold tone
    # Who on the staff list has a dial-out PIN (never the PIN). Filled in by the router.
    staff_with_pin: list[str] = Field(default_factory=list)
    show_server_status: bool = False
    appointments_enabled: bool = True
    branding_allowed: bool = False

    notification_email: str | None = None
    email_trigger: str = "all"
    email_include_transcript: bool = False
    report_attachment_domains: list[str] = Field(default_factory=list)

    asterisk_trunk: str | None = None
    asterisk_context: str | None = None
    sip_extension: str | None = None
    # Whether a SIP password is saved; never the password. Not a column: routers/tenants.py fills it in.
    has_sip_password: bool = False

    is_active: bool
    created_at: datetime
    # No active Owner ("Needs an owner" on the operator's list). Not a column: routers/tenants.py fills it in.
    needs_owner: bool = False


class AiNoticeOut(BaseModel):
    enabled: bool  # whether the notice plays at all
    text: str  # what callers would hear, enabled or not (so the wording can still be previewed while off)
    is_default: bool  # no wording of the organisation's own is saved
    audio_ready: bool  # recorded; until then the AI says it on each call
    # Why the saved wording isn't used (callers hear the default), e.g. after a rename made it too long; else None.
    problem: str | None = None


class AiNoticePreview(BaseModel):
    model_config = STRICT_INPUT

    template: NoticeTemplate | None = None  # null or "": the default wording


class ConfirmName(BaseModel):
    """Clear history / Remove organisation: the organisation's name, typed to confirm."""
    model_config = STRICT_INPUT

    confirm_name: str = Field(max_length=1000)


class ErasedCounts(BaseModel):
    calls: int  # call records with their transcripts, voicemail messages included
    questions: int  # "Couldn't answer" questions
    usage_hours: int  # hourly usage figures
    test_calls: int
    dead_letters: int  # unsaved call records waiting to be sent again
    report_templates: int  # saved report templates that name a caller number
    report_downloads: int  # background report downloads, with their files


class HistoryCleared(BaseModel):
    erased: ErasedCounts


class ReturnCallStatusOut(BaseModel):
    """How the link to the phone system's call records is doing (#58). `state` is "off" when the setting is off."""
    enabled: bool
    state: Literal["off", "connecting", "connected", "reconnecting", "stopped"]
    detail: str | None = None
    last_event_at: datetime | None = None
    events_24h: int = 0
    no_records_warning: str | None = None


class PbxTestRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pbx_host: str | None = None
    pbx_port: int | None = Field(default=None, ge=1, le=65535)
    ami_username: str | None = None
    ami_password: str | None = None


class RecognitionTest(BaseModel):
    """Settings → Staff directory → Test recognition: a caller ID (and name) as the phone system might send it. The
    staff list and recognition settings as they are on the form, not yet saved; any left out are the saved ones."""
    model_config = STRICT_INPUT

    caller_id: Annotated[str, StringConstraints(max_length=200)]
    caller_name: Annotated[str, StringConstraints(max_length=200)] | None = None
    staff_directory: StaffDirectory | None = None
    staff_extension_length: StaffExtensionLength | None = None
    staff_strip_prefixes: StaffPrefixes | None = None
    staff_match_caller_name: bool | None = None


class RecognitionTestOut(BaseModel):
    """Who a call with that caller ID would be greeted as: telephony/staff_calls.match's answer."""
    status: Literal["recognised", "ambiguous", "not_recognised"]
    names: list[str]
    rule: Literal["extension", "prefix", "last_digits", "name"] | None = None
    digits: str  # the caller ID as the match reads it
