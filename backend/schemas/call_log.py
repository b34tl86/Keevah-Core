from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_serializer, model_validator

from backend.models import Disposition, Speaker
from backend.schemas.common import STRICT_INPUT, Extension, JsonDatetime, ShortText

CallerId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
StaffMatch = Literal["recognised", "ambiguous", "not_recognised", "unavailable"]  # telephony/staff_calls.py
StaffMatchRule = Literal["extension", "prefix", "last_digits", "name"]
LongText = Annotated[str, StringConstraints(max_length=20000)]
LanguageCode = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]


class TranscriptEntry(BaseModel):
    model_config = STRICT_INPUT

    speaker: Annotated[Speaker, Field(strict=False)]
    text: Annotated[str, StringConstraints(max_length=10000)]
    timestamp_ms: Annotated[int, Field(ge=0)]


class SecurityFlag(BaseModel):
    """A caller turn that tried to get the receptionist's instructions out of it. No text when only the after-call
    summary noticed it."""

    model_config = STRICT_INPUT

    kind: Literal["asked_for_instructions"]
    text: Annotated[str, StringConstraints(max_length=500)] | None = None
    timestamp_ms: Annotated[int, Field(ge=0)] | None = None


class TransferAttempt(BaseModel):
    model_config = STRICT_INPUT

    department: Annotated[str, StringConstraints(max_length=50)] | None
    person: Annotated[str, StringConstraints(max_length=50)] | None = None
    style: Literal["cold", "warm", "takeover"]
    outcome: Literal["put_through", "accepted", "declined", "no_answer"]
    notes_due: bool = False
    # The colleague's answer when they were asked whether they want the notes (#74): it sends to people set to "ask".
    notes_yes: bool | None = None
    # Staff dialling out: the outside number (E.164) and the contact it's saved as. Never "put through to staff".
    dialled: Annotated[str, StringConstraints(pattern=r"^\+971[0-9]{8,9}$")] | None = None
    contact: Annotated[str, StringConstraints(max_length=80)] | None = None
    # A takeover from the dashboard (#16, #17): who pressed it, and whether it went to the fallback or their own phone.
    by: Annotated[str, StringConstraints(max_length=80)] | None = None
    reason: Literal["fallback", "taken", "sent"] | None = None
    # When it happened (ISO 8601, UTC), for "Taken by Sam Lee (Receptionist) at 10:42". Kept as sent: it goes into JSON.
    at: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T[0-9:.+Z-]{8,20}$")] | None = None
    # The transfer happened while the office was closed (#82): telephony sends true only then; the call log shows a moon.
    after_hours: bool | None = None

    @model_serializer(mode="wrap")
    def _without_empty_dial_out(self, handler):
        """A transfer to a department or person is stored as before: the dial-out keys only when there is one."""
        data = handler(self)
        for key in ("notes_yes", "dialled", "contact", "by", "reason", "at", "after_hours"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class ReturnCallRecord(BaseModel):
    """The caller was ringing back a colleague (#58): who, whether the caller confirmed it, and how it ended."""
    model_config = STRICT_INPUT

    extension: Extension
    confirmed: bool | None = None
    outcome: Literal["put_through", "message", "declined"] | None = None


PersonLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]


class MeetingPerson(BaseModel):
    """Someone who was asked into a meeting (#57), and what came of it."""
    model_config = STRICT_INPUT

    label: PersonLabel
    kind: Literal["caller", "staff", "department", "outside", "keeva"]
    number: Annotated[str, StringConstraints(pattern=r"^[+0-9]{1,20}$")] | None = None
    added_by: ShortName | None = None
    outcome: Literal["joined", "no_answer", "declined", "failed"]
    joined_at: JsonDatetime | None = None
    left_at: JsonDatetime | None = None
    dropped_by: ShortName | None = None


class MeetingRecord(BaseModel):
    """A meeting held on a call (#57): who asked, how it ended and everyone who was in or asked in."""
    model_config = STRICT_INPUT

    asked_by: ShortName
    asked_by_user_id: int | None = None
    via: Literal["dashboard", "phone"] = "dashboard"
    asked_by_extension: Extension | None = None
    started_at: JsonDatetime
    ended_at: JsonDatetime
    end_reason: Literal["last_left", "ended", "lost"]
    ended_by: ShortName | None = None
    notes: bool = False
    notes_started_at: JsonDatetime | None = None
    notes_ended_reason: Literal["asked", "limit", "meeting_ended", "failed"] | None = None
    email: Literal["sent", "no_address", "no_tls", "not_allowed", "failed"] | None = None
    people: Annotated[list[MeetingPerson], Field(max_length=30)]


class CallLogIngest(BaseModel):
    model_config = STRICT_INPUT

    call_uuid: str | None = None
    caller_id: CallerId
    caller_line_type: Literal["mobile", "landline", "international", "withheld"] | None = None
    caller_recognition: Literal["recognised", "asked", "matched", "none"] | None = None
    caller_name: ShortText | None = None
    caller_company: ShortText | None = None
    # How the caller said their name (#68); kept only when it's plain letters (ingest_call), never rejected for it.
    caller_say_as: ShortText | None = None
    reference_number: Annotated[str, StringConstraints(max_length=100)] | None = None
    intent_detected: Annotated[str, StringConstraints(max_length=50)] | None = None
    disposition: Annotated[Disposition, Field(strict=False)]
    duration_seconds: Annotated[int, Field(ge=0)] = 0
    started_at: JsonDatetime
    ended_at: JsonDatetime | None = None
    transferred_to_extension: Extension | None = None
    transfer_warm: bool = False
    ai_summary: LongText | None = None
    action_items: Annotated[list[Annotated[str, StringConstraints(max_length=500)]], Field(max_length=50)] | None = None
    callback_number: Annotated[str, StringConstraints(max_length=64)] | None = None
    voicemail_message: LongText | None = None
    end_reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    # Who the caller ID belonged to on the staff list (issue #28); left out by a telephony service older than it.
    caller_id_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None
    staff_match: StaffMatch | None = None
    staff_match_names: Annotated[list[Annotated[str, StringConstraints(max_length=50)]], Field(max_length=10)] | None = None
    staff_match_rule: StaffMatchRule | None = None
    transcripts: Annotated[list[TranscriptEntry], Field(max_length=5000)] = Field(default_factory=list)
    unanswered_questions: Annotated[list[ShortText], Field(max_length=20)] = Field(default_factory=list)
    transfer_attempts: Annotated[list[TransferAttempt], Field(max_length=10)] = Field(default_factory=list)
    security_flags: Annotated[list[SecurityFlag], Field(max_length=10)] = Field(default_factory=list)
    # A frustrated or stuck caller (issue #42), and why in a few words; left out by a telephony service older than it.
    needs_attention: bool = False
    attention_reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    # Reports (#49): left out by a telephony service older than them.
    department_noted: Annotated[str, StringConstraints(max_length=64)] | None = None
    summary_department: Annotated[str, StringConstraints(max_length=64)] | None = None
    transfer_wait_seconds: Annotated[int, Field(ge=0, le=86400)] | None = None
    # English summaries (#54): ISO 639-1 codes in order of first use; left out by a telephony service older than it.
    languages: Annotated[list[LanguageCode], Field(max_length=5)] | None = None
    # Return calls (#58): left out by a telephony service older than it.
    return_call: ReturnCallRecord | None = None
    # Meetings (#57): kind "meeting" comes with its record, and a call has none.
    kind: Literal["call", "meeting"] = "call"
    meeting: MeetingRecord | None = None
    # Call recording (#32), left out by a telephony service older than it: the Ogg Opus file as base64, and why there
    # isn't one (or why it stops short). The service judges the size, so a big one never fails the call's record.
    recording: str | None = None
    recording_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None

    @model_validator(mode="after")
    def _meeting_needs_its_record(self):
        if (self.kind == "meeting") != (self.meeting is not None):
            raise ValueError("a meeting needs its meeting record, and a call has none")
        return self

    @field_validator("call_uuid")
    @classmethod
    def _uuid(cls, v: str | None) -> str | None:
        return None if v is None else str(UUID(v))

    @field_validator("languages")
    @classmethod
    def _distinct_languages(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else list(dict.fromkeys(v))

    @field_validator("disposition")
    @classmethod
    def _not_blocked(cls, v: Disposition) -> Disposition:
        if v == Disposition.blocked:  # only the backend's own screening logs a blocked call (issue #35)
            raise ValueError("a call the AI answered can't be a blocked call")
        return v


class TranscriptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    speaker: Speaker
    text: str
    timestamp_ms: int


class CallLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    call_uuid: str | None
    caller_id: str
    caller_line_type: str | None = None
    caller_recognition: str | None = None
    caller_name: str | None
    caller_company: str | None
    reference_number: str | None
    intent_detected: str | None
    disposition: Disposition
    duration_seconds: int
    started_at: datetime
    ended_at: datetime | None
    transferred_to_extension: str | None
    transfer_warm: bool
    transfer_attempts: list[TransferAttempt] = Field(default_factory=list)
    returned_at: datetime | None
    is_test: bool
    flagged: bool = False
    spam_reason: str | None = None  # likely spam (issue #35): "no_speech", "short_repeat" or "many_calls"
    needs_attention: bool = False  # the caller was frustrated or stuck (issue #42)
    languages: list[str] | None = None  # spoken on the call, ISO 639-1; null: unknown (#54)
    return_call: ReturnCallRecord | None = None  # the colleague the caller was ringing back (#58)
    kind: str = "call"  # "call" or "meeting" (#57)
    meeting: MeetingRecord | None = None
    callback_number: str | None = None  # the number the caller left, so a row can offer "Call back"
    contact_company: str | None = None  # the company saved on the caller's contact; caller_company wins when set
    created_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    caller_id: str
    caller_line_type: str | None = None
    caller_recognition: str | None = None
    caller_name: str | None
    caller_company: str | None
    callback_number: str | None
    voicemail_message: str | None
    started_at: datetime


class HungUpOut(BaseModel):
    """A caller who hung up before anyone dealt with them (reception view, #64): who they were and when."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    caller_id: str
    caller_line_type: str | None = None
    caller_recognition: str | None = None
    caller_name: str | None
    caller_company: str | None
    started_at: datetime
    duration_seconds: int


class MessagePage(BaseModel):
    items: list[MessageOut]
    total: int


class CallLogDetail(CallLogOut):
    ai_summary: str | None
    action_items: list[str] | None
    voicemail_message: str | None
    end_reason: str | None
    caller_id_name: str | None = None
    staff_match: str | None = None
    staff_match_names: list[str] | None = None
    staff_match_rule: str | None = None
    security_flags: list[SecurityFlag] | None = None
    attention_reason: str | None = None  # why it needed attention, in a few words: like the summary, always shown
    transcripts: list[TranscriptOut]
    receptionist_name: str | None = None  # the organisation's current receptionist name, not as of the call
    transcripts_hidden: bool = False  # True: transcripts == [] because the person can't read transcripts
    # {"state": "recorded" | "not_recorded", "seconds", "reason"}; null: not recorded and nothing to say (#32)
    recording: dict | None = None


class CallLogPage(BaseModel):
    items: list[CallLogOut]
    total: int
    page: int
    page_size: int
