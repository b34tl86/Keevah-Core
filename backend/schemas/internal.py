from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_serializer

from backend.schemas.call_log import StaffMatch, StaffMatchRule
from backend.schemas.common import STRICT_INPUT, JsonDatetime, ShortText

LiveStatus = Literal["answered", "in_progress", "transferring", "voicemail", "ending", "ended", "meeting"]


class DepartmentTransfer(BaseModel):
    """What telephony needs to know about a department; never anyone's address."""
    transfer: Literal["cold", "warm"]
    send_notes: Literal["always", "ask", "never"]  # "always" when anyone in it gets every call's notes (#74)
    ask_notes: bool = False  # whoever answers is asked whether they want the notes (someone in it is set to ask)
    ring: Literal["department", "fallback"] = "department"  # fallback: the call rings the fallback extension
    hours_mode: Literal["office", "always", "custom"] = "office"
    opening_hours: dict[str, list[list[str]]] | None = None
    after_hours_reasons: str | None = None
    backup_number: str | None = None

    @model_serializer(mode="plain")
    def _serialize(self) -> dict:
        out: dict = {
            "transfer": self.transfer,
            "send_notes": self.send_notes,
            "ask_notes": self.ask_notes,
            "ring": self.ring,
        }
        if self.hours_mode != "office":
            out["hours_mode"] = self.hours_mode
        if self.opening_hours is not None:
            out["opening_hours"] = self.opening_hours
        if self.after_hours_reasons is not None:
            out["after_hours_reasons"] = self.after_hours_reasons
        if self.backup_number is not None:
            out["backup_number"] = self.backup_number
        return out


class StaffPerson(BaseModel):
    """One person the AI may put a caller through to by name."""
    name: str
    extension: str
    department: str | None = None
    send_notes: Literal["always", "ask", "never"] = "never"  # their call notes (#74); never their address


class ContactEntry(BaseModel):
    """One saved outside number staff may dial by name; sent only when the organisation allows dialling out."""
    name: str
    number: str  # E.164


class OpenMessage(BaseModel):
    when: str  # "today", "yesterday", "on Monday", "on 3 November"
    department: str | None = None


class ReturningCaller(BaseModel):
    """What the receptionist may know about a caller from their caller ID alone: never what they said."""
    name: str | None = None
    open_message: OpenMessage | None = None
    # From their contact (#68): how the name is said, and their company. Never notes or an email address.
    say_as: str | None = None
    company: str | None = None
    line_type: str | None = None
    shared: bool = False

    @model_serializer(mode="plain")
    def _serialize(self) -> dict:
        if self.shared:
            return {"line_type": self.line_type, "shared": True}
        return {
            "name": self.name,
            "open_message": self.open_message,
            "say_as": self.say_as,
            "company": self.company,
        }


class CallerContextRequest(BaseModel):
    model_config = STRICT_INPUT

    tenant_id: int
    caller_id: str | None = None
    given_name: Annotated[str, StringConstraints(max_length=80)]


class NameSoundOut(BaseModel):
    """How the organisation says a name (#68), for Keeva's prompt."""
    name: str
    say_as: str


class ReturnCallMatch(BaseModel):
    """The colleague who missed-called this caller (#58): their extension, when (spoken, in the organisation's time)
    and whether several colleagues did."""
    extension: str
    when: str
    several: bool = False


class TelephonyConfig(BaseModel):
    tenant_id: int
    tenant_name: str
    ai_persona_prompt: str
    ai_voice: str = "Aoede"
    receptionist_name: str | None = None
    noise_reduction: bool = True
    english_summaries: bool = True
    time_zone: str = "UTC"
    opening_hours: dict[str, list[list[str]]] | None = None
    ai_fallback_extension: str
    department_extensions: dict[str, str]
    department_options: dict[str, DepartmentTransfer] = {}
    staff_directory: list[StaffPerson] = []
    # How the PBX shows a staff extension in the caller ID (telephony/staff_calls.py Rules).
    staff_extension_length: int | None = None
    staff_strip_prefixes: list[str] = []
    staff_match_caller_name: bool = False
    # Staff dialling out: the switch, the PBX's outside-line prefix, and the contacts they may ask for by name
    # (sent only when dialling out is on).
    dial_out_enabled: bool = False
    outside_line_prefix: str = ""
    contacts: list[ContactEntry] = []
    # How the organisation says some names (#68), for every call.
    name_sounds: Annotated[list[NameSoundOut], Field(max_length=100)] = []
    # Meetings (#57): the switch and the most people in one meeting.
    meetings_enabled: bool = False
    meetings_max_people: int = 6
    meetings_notes_minutes: int = 60
    # The recording of the fixed notice each leg joining a meeting with notes hears; None while meetings are off.
    meeting_notice_key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    # Call recording (#32): whether to record, and the departments whose calls are never recorded.
    recording: dict = Field(default_factory=lambda: {"enabled": False, "excluded_departments": []})
    # Notice frustrated callers (issue #42), and what Keeva does then: "offer" a person or "transfer" at once.
    frustration_detection: bool = True
    frustration_action: Literal["offer", "transfer"] = "offer"
    press_zero_enabled: bool = False  # a caller pressing 0 reaches the fallback extension
    after_hours_press_zero_department: str | None = None
    ring_seconds: int = 25
    max_call_minutes: int = 30
    silence_prompt_seconds: int = 15
    silence_hangup_seconds: int = 30
    # Platform-wide, chosen on the System page; sent with every call so a change applies to the next call.
    live_model: str
    summary_model: str
    summary_fallback_model: str | None = None
    # The Gemini API key entered in the dashboard (or .env's), likewise sent with every call so a new key applies to
    # the next one. Only on this loopback-only, shared-secret route; never logged (repr off). None: no key.
    gemini_api_key: str | None = Field(None, repr=False)
    has_knowledge: bool = False
    # The AI notice: text (never empty when set; the default wording when the organisation has none of its own) and
    # the key naming its recording in AI_NOTICE_DIR, without which the AI is told to say the notice itself. Both are
    # None when the organisation has turned the notice off (Tenant.ai_notice_enabled).
    ai_notice_text: Annotated[str, StringConstraints(min_length=1)] | None = None
    ai_notice_key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    # What callers hear while they wait, resolved for calls (backend/services/waiting_audio.py telephony_config).
    waiting_audio: dict | None = None
    # Appointment booking (issue #39): {"types": [{"name", "minutes"}], "time_zone"} when the organisation has it set
    # up; None: Keeva isn't offered the booking tools.
    booking: dict | None = None
    # A returning caller (issue #41), for a config asked for with the call's caller ID: their name and any message
    # still waiting. None: not recognised, or the organisation has it turned off.
    returning_caller: ReturningCaller | None = None
    # A missed outbound call to this caller within the window (#58), for a config asked for with the caller ID.
    return_call: ReturnCallMatch | None = None


class LivePerson(BaseModel):
    """One person in a meeting, as the live card shows them (#57)."""
    model_config = STRICT_INPUT

    id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}$")]
    label: Annotated[str, StringConstraints(max_length=80)]
    kind: Literal["caller", "staff", "department", "outside", "keeva"]
    state: Literal["ringing", "in", "left", "no_answer", "declined", "failed"]
    joined_at: JsonDatetime | None = None
    user_id: int | None = None


class LiveMeeting(BaseModel):
    model_config = STRICT_INPUT

    asked_by: Annotated[str, StringConstraints(max_length=80)]
    started_at: JsonDatetime
    max_people: int
    people: Annotated[list[LivePerson], Field(max_length=20)]
    notes: bool = False  # Keeva is in the room taking notes


class LiveCallUpdate(BaseModel):
    model_config = STRICT_INPUT

    call_uuid: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    tenant_id: int
    caller_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    # Who the caller ID belongs to on the staff list (issue #28), for the live call card.
    caller_id_name: Annotated[str, StringConstraints(max_length=80)] | None = None
    staff_match: StaffMatch | None = None
    staff_match_names: Annotated[list[Annotated[str, StringConstraints(max_length=50)]], Field(max_length=10)] | None = None
    staff_match_rule: StaffMatchRule | None = None
    caller_name: ShortText | None = None
    caller_company: ShortText | None = None
    intent: Annotated[str, StringConstraints(max_length=50)] | None = None
    department: Annotated[str, StringConstraints(max_length=50)] | None = None
    status: LiveStatus | None = None
    started_at: JsonDatetime | None = None
    # A frustrated or stuck caller (issue #42): the live card shows Needs attention, and why.
    needs_attention: bool | None = None
    attention_reason: Annotated[str, StringConstraints(max_length=200)] | None = None
    # While the call is a meeting (#57): who is in the room.
    meeting: LiveMeeting | None = None


class TestCallClaim(BaseModel):
    """A test call's one-off token (from KEEVAH_TEST on the channel), the organisation whose route ran, and the
    telephony service's id for the call."""

    __test__ = False
    model_config = STRICT_INPUT

    token: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    tenant_id: int
    call_uuid: Annotated[str, StringConstraints(min_length=36, max_length=36)]

    @field_validator("call_uuid")
    @classmethod
    def _uuid(cls, v: str) -> str:
        return str(UUID(v))


class TestCallClaimOut(BaseModel):
    __test__ = False

    ok: bool
    reason: str | None = None
    # A waiting audio test: {"department": name or None, "seconds": how long it plays}; None for Setup's test.
    waiting_test: dict | None = None


class TestCallFinished(BaseModel):
    """A waiting audio test call has ended (it makes no call record)."""
    __test__ = False
    model_config = STRICT_INPUT

    tenant_id: int
    call_uuid: Annotated[str, StringConstraints(min_length=36, max_length=36)]


class DialOutRequest(BaseModel):
    """A recognised member of staff asked Keevah to dial an outside number and keyed in their PIN."""
    model_config = STRICT_INPUT

    tenant_id: int
    call_uuid: Annotated[str, StringConstraints(max_length=64)]
    staff: Annotated[str, StringConstraints(min_length=1, max_length=50)]
    pin: Annotated[str, StringConstraints(max_length=8)] = Field(repr=False)
    number: Annotated[str, StringConstraints(max_length=40)]
    # The name they gave a new number ("Ahmed at Emaar"); none for a saved contact or a number they didn't name.
    name: Annotated[str, StringConstraints(max_length=80)] | None = None


class DialOutResult(BaseModel):
    ok: bool
    # Why not: dialling out is off, the number isn't a UAE mobile or landline, no PIN is set for them, it's locked
    # (five wrong in an hour), or this one was wrong.
    reason: Literal["off", "bad_number", "no_pin", "locked", "wrong_pin"] | None = None
    dial: str | None = None  # what the PBX dials: the outside-line prefix, then the national number
    number: str | None = None  # E.164
    contact: str | None = None  # the contact it's saved as


class ScreenCall(BaseModel):
    """A new call, before the AI answers: is its caller blocked (issue #35)?"""
    model_config = STRICT_INPUT

    tenant_id: int
    call_uuid: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    caller_id: Annotated[str, StringConstraints(max_length=256)] = ""
    caller_name: Annotated[str, StringConstraints(max_length=256)] | None = None


class ScreenResult(BaseModel):
    blocked: bool
    # What the blocked caller gets: hung up on, a short recorded message (the recording's key, as the AI notice's),
    # or the fallback extension.
    action: Literal["hang_up", "message", "fallback"] | None = None
    message_key: str | None = None
    fallback_extension: str | None = None
