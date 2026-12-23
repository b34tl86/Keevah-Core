import enum
from datetime import datetime

from sqlalchemy import JSON, Enum, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow
from backend.models.types import EncryptedJSON, EncryptedText


class Disposition(str, enum.Enum):
    completed = "completed"
    transferred = "transferred"
    voicemail = "voicemail"
    abandoned = "abandoned"
    # On a blocklist (issue #35): turned away before the AI answered. Never usage; counted apart in the tally.
    blocked = "blocked"


class Speaker(str, enum.Enum):
    ai = "ai"
    caller = "caller"


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_log_id: Mapped[int] = mapped_column(ForeignKey("call_logs.id", ondelete="CASCADE"), index=True)
    speaker: Mapped[Speaker] = mapped_column(Enum(Speaker, native_enum=False, length=10))
    text: Mapped[str] = mapped_column(EncryptedText)
    timestamp_ms: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CallLog(Base):
    __tablename__ = "call_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    call_uuid: Mapped[str | None] = mapped_column(String(36), unique=True)
    caller_id: Mapped[str] = mapped_column(String(64), index=True)
    caller_line_type: Mapped[str | None] = mapped_column(String(16), default=None)
    caller_recognition: Mapped[str | None] = mapped_column(String(24), default=None)
    caller_name: Mapped[str | None] = mapped_column(String(200))
    caller_say_as: Mapped[str | None] = mapped_column(String(60))  # how the caller said their name (#68)
    caller_company: Mapped[str | None] = mapped_column(String(200))
    reference_number: Mapped[str | None] = mapped_column(String(100))
    intent_detected: Mapped[str | None] = mapped_column(String(50))
    disposition: Mapped[Disposition] = mapped_column(Enum(Disposition, native_enum=False, length=20))
    duration_seconds: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime] = mapped_column(index=True)
    ended_at: Mapped[datetime | None]
    transferred_to_extension: Mapped[str | None] = mapped_column(String(32))
    transfer_warm: Mapped[bool] = mapped_column(default=False)
    ai_summary: Mapped[str | None] = mapped_column(EncryptedText)
    action_items: Mapped[list[str] | None] = mapped_column(EncryptedJSON)
    callback_number: Mapped[str | None] = mapped_column(String(64))
    voicemail_message: Mapped[str | None] = mapped_column(EncryptedText)
    # When staff rang the caller back about a voicemail, or dealt with a caller who hung up early (reception view);
    # null while it is still waiting.
    returned_at: Mapped[datetime | None]
    # A call placed from the settings page to try the set-up; never counted in usage, messages or the board.
    is_test: Mapped[bool] = mapped_column(default=False)
    # Why the call ended, as the telephony service saw it (caller_hangup, end_call, connect_failed, ...).
    end_reason: Mapped[str | None] = mapped_column(String(40))
    # Who the caller ID belonged to on the staff list (issue #28): the caller ID name the phone system sent, then
    # recognised / ambiguous / not_recognised / unavailable (no staff list), the people and the rule that matched.
    # Null on calls from before it was recorded.
    caller_id_name: Mapped[str | None] = mapped_column(String(80))
    staff_match: Mapped[str | None] = mapped_column(String(20))
    staff_match_names: Mapped[list[str] | None] = mapped_column(JSON)
    staff_match_rule: Mapped[str | None] = mapped_column(String(20))
    # Every department the call was offered to, in order: [{department, style, outcome, notes_due}].
    transfer_attempts: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default="[]")
    # The caller tried to get the receptionist's instructions or settings out of it, or to override its rules.
    flagged: Mapped[bool] = mapped_column(default=False, server_default="0", index=True)
    # What they said, as [{kind, text, timestamp_ms}]; encrypted like the transcript.
    security_flags: Mapped[list[dict] | None] = mapped_column(EncryptedJSON)
    # Likely spam (issue #35): "no_speech", "short_repeat" or "many_calls"; null when it doesn't look like spam.
    spam_reason: Mapped[str | None] = mapped_column(String(20), default=None)
    # The caller was frustrated or stuck (issue #42), and why in a few words ("Asked for a person"); the reason is
    # encrypted like the transcript, since Keeva writes it and it may echo the caller.
    needs_attention: Mapped[bool] = mapped_column(default=False, server_default="0", index=True)
    attention_reason: Mapped[str | None] = mapped_column(EncryptedText)
    # Languages spoken on the call (#54), ISO 639-1 codes in order of first use; null: unknown.
    languages: Mapped[list[str] | None] = mapped_column(JSON)
    # What the call was about: Keeva's note, else who it reached, else the summary's pick; null: no department.
    department: Mapped[str | None] = mapped_column(String(64))
    # The person the call was put through to, by name; null when it reached no one by name.
    put_through_to: Mapped[str | None] = mapped_column(String(120))
    # Seconds the caller waited for a transfer; null: they never waited, or the call is from before it was measured.
    transfer_wait_seconds: Mapped[int | None]
    # The call came outside opening hours; null: the organisation has no opening hours.
    after_hours: Mapped[bool | None]
    # The caller's number in E.164 with the organisation's country code; null: not a phone number (or not read yet).
    caller_e164: Mapped[str | None] = mapped_column(String(16))
    # The caller was ringing back a colleague (#58): {extension, confirmed, outcome}; null: not a return call.
    return_call: Mapped[dict | None] = mapped_column(JSON)
    return_call_matched: Mapped[bool] = mapped_column(default=False, server_default="0", index=True)
    # "call" or "meeting" (#57): a Meeting is the call's own row, with its people in `meeting`.
    kind: Mapped[str] = mapped_column(String(10), default="call", server_default="call", index=True)
    meeting: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # The call's recording (#32): the encrypted file's name in the recordings folder, its length, and a short reason
    # when it isn't there ("too long" can sit beside a recording). Null on calls that weren't recorded.
    recording_name: Mapped[str | None] = mapped_column(String(64))
    recording_seconds: Mapped[int | None]
    recording_note: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        Index("ix_call_logs_tenant_started", "tenant_id", "started_at"),
        Index("ix_call_logs_tenant_department", "tenant_id", "department"),
        Index("ix_call_logs_tenant_disposition", "tenant_id", "disposition"),
        # Built by the caller-number job once every call is filled (caller_numbers), not at upgrade.
        Index("ix_call_logs_tenant_caller_e164", "tenant_id", "caller_e164"),
    )

    transcripts: Mapped[list[Transcript]] = relationship(
        order_by=Transcript.timestamp_ms, cascade="all, delete-orphan"
    )
