from datetime import datetime

from sqlalchemy import JSON, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    subdomain: Mapped[str] = mapped_column(String(63), unique=True, index=True)
    pbx_host: Mapped[str] = mapped_column(String(255))
    pbx_port: Mapped[int] = mapped_column(default=5038)
    ami_username: Mapped[str] = mapped_column(String(100))
    ami_password_enc: Mapped[str] = mapped_column(Text)
    ai_persona_prompt: Mapped[str] = mapped_column(Text)
    ai_voice: Mapped[str] = mapped_column(String(50), default="Aoede")
    # The name the AI introduces itself with ("Demo Company, this is Sarah speaking"); none by default.
    receptionist_name: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # The AI notice every call opens with, in the organisation's own words; None means the default wording
    # (backend/services/ai_notice.py).
    ai_notice_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Whether the AI notice plays at all. Default on: in many jurisdictions disclosing that callers are speaking
    # with an AI, and that the call is recorded, is a legal requirement, not just a product choice. An org that
    # turns this off is making that compliance call for itself.
    ai_notice_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Turn down steady background noise in callers' audio before Gemini hears it (telephony/noise.py).
    noise_reduction: Mapped[bool] = mapped_column(Boolean, default=True)
    english_summaries: Mapped[bool] = mapped_column(Boolean, default=True)  # summaries in English (#54)
    # IANA name, e.g. "Asia/Dubai". Opening hours are in this zone; the AI is told the local time.
    time_zone: Mapped[str] = mapped_column(String(64), default="UTC")
    # {"mon": [["09:00", "18:00"]], ...}; None means always open. See telephony/hours.py.
    opening_hours: Mapped[dict[str, list[list[str]]] | None] = mapped_column(JSON, nullable=True)
    # Delete call history older than this many days; None keeps it forever.
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Delete the audit lines of who opened a call or its transcript after this many days; None keeps them (#71).
    activity_view_days: Mapped[int | None] = mapped_column(Integer, nullable=True, default=365)
    # Call handling: how long an agent's phone rings, the longest call, and the silent-caller check.
    ring_seconds: Mapped[int] = mapped_column(Integer, default=25)
    max_call_minutes: Mapped[int] = mapped_column(Integer, default=30)
    silence_prompt_seconds: Mapped[int] = mapped_column(Integer, default=15)
    silence_hangup_seconds: Mapped[int] = mapped_column(Integer, default=30)
    # The reception view: a caller waiting during a transfer turns amber, then red, after this many seconds.
    wait_amber_seconds: Mapped[int] = mapped_column(Integer, default=30)
    wait_red_seconds: Mapped[int] = mapped_column(Integer, default=60)
    # Phone wiring on Keevah's own Asterisk, set by a super admin: the trunk to the organisation's PBX (the PJSIP
    # endpoint, e.g. "acme-pbx") and the route its calls arrive on (the dialplan context, e.g. "from-acme").
    # No two organisations share either; the test call checks them before dialling.
    asterisk_trunk: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    asterisk_context: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    # The SIP extension Keevah's Asterisk registers to the PBX as (the AI receptionist's, e.g. "8000") and its
    # password (encrypted). With the trunk and route above, Keevah writes the organisation's Asterisk configuration
    # (services/asterisk_config.py). Set by a super admin.
    sip_extension: Mapped[str | None] = mapped_column(String(15), nullable=True)
    sip_password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_fallback_extension: Mapped[str] = mapped_column(String(32))
    department_extensions: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    # Per department: {"transfer": "cold"|"warm", "notes_email": str|None, "send_notes": "always"|"ask"|"never"}.
    # A department with no entry uses the defaults (warm, no notes). Names not in department_extensions are ignored.
    department_options: Mapped[dict[str, dict]] = mapped_column(JSON, default=dict, server_default="{}")
    # The people callers can ask for by name: [{"name", "extension", "department": key or None}]. Two may share an
    # extension; a department that no longer exists is cleared when departments are saved.
    staff_directory: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default="[]")
    # Staff recognition (issue #28): how the PBX shows a staff extension in the caller ID (telephony/staff_calls.py).
    # A longer number matches by its last staff_extension_length digits (none: exact only); digits in
    # staff_strip_prefixes may come before an extension; staff_match_caller_name lets the caller ID name name them.
    staff_extension_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staff_strip_prefixes: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    staff_match_caller_name: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Who on the staff list "Email this call to a member" offers (routers/call_logs.py _StaffGate): "off", nobody;
    # "domains", an address at a domain an Owner or Admin signs in with, never a public provider (v1.23.0's rule, and
    # every organisation's until it is changed); "anyone", any plain address. Changed with settings.sharing.
    staff_share_mode: Mapped[str] = mapped_column(String(10), default="domains", server_default="domains")
    # A call's transcript may be emailed to staff-directory people too (they have no Keevah account). Off for every
    # organisation until someone with settings.sharing who can read transcripts turns it on.
    staff_transcripts: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Staff calling from their extension may ask Keevah to dial a UAE number, after their PIN (models/staff_pin.py).
    # Off until the organisation turns it on: the calls are on its phone bill.
    dial_out_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Staff may send a call in progress to the fallback extension from the dashboard (issue #16); off by default.
    allow_live_transfer: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Return calls (#58): a caller ringing back a missed outbound call is put through to the colleague who rang them,
    # when the call was within return_calls_window_hours (24, 48 or 72). Off until the organisation turns it on.
    return_calls_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    return_calls_window_hours: Mapped[int] = mapped_column(Integer, default=48, server_default="48")
    # Meetings (#57): staff may bring colleagues into a live call. Off until the organisation turns it on.
    meetings_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    meetings_max_people: Mapped[int] = mapped_column(Integer, default=6, server_default="6")
    meetings_notes_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    # Call recording (#32): off until the organisation turns it on (needs the AI notice to say the call is recorded).
    # keep_days 30/90/180/365 or None (kept until deleted); the excluded departments' calls are never recorded.
    call_recording_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    call_recording_keep_days: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    call_recording_excluded_departments: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    call_recording_in_backups: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Notice frustrated callers (issue #42): on by default. What Keeva does then: "offer" a person, or "transfer"
    # (put them through straight away: the right department if she knows it, else the fallback).
    frustration_detection: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    frustration_action: Mapped[str] = mapped_column(String(16), default="offer", server_default="offer")
    # Callers pressing 0 reach the fallback extension: off until an admin turns it on, so a stray key does nothing.
    press_zero_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Optional department (e.g. security) to ring when 0 is pressed after office hours (#82).
    after_hours_press_zero_department: Mapped[str | None] = mapped_column(String(50), nullable=True, default=None)
    # Returning callers (issue #41): Keeva is told a returning caller's name and any message still waiting, from the
    # contacts and the last recognise_days of calls; callers who give their name are saved as contacts. Local numbers
    # are read with country_code ("971": the UAE) so local and international forms match.
    recognise_callers: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    recognise_landline_callers: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    recognise_days: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    save_caller_contacts: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    country_code: Mapped[str] = mapped_column(String(3), default="971", server_default="971")
    # Digits the PBX needs before an outside number ("9", say); empty for none.
    outside_line_prefix: Mapped[str] = mapped_column(String(4), default="", server_default="")
    # What callers hear while they wait (warm transfers, the fallback and takeovers): {"default": choice,
    # "departments": {name: choice}}, as backend/schemas/waiting_audio.py. None: the hold tone, no messages.
    waiting_audio: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True, default=None)
    # Spam and robocall blocking (issue #35): {"action": "hang_up"|"message"|"fallback", "message": str|None,
    # "auto_block": bool}, as backend/services/call_blocking.py reads it. None: hang up, no auto-block.
    call_blocking: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True, default=None)

    # Its admins and viewers see server status on their dashboard (plain states only); set by super admins.
    show_server_status: Mapped[bool] = mapped_column(Boolean, default=False)
    # Appointments (#60): operators switch it off per organisation; bookings and calendars are kept while it is off.
    appointments_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Branding (#22): super admins allow it per organisation; the colour and footer are kept while it is off.
    branding_allowed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    brand_color: Mapped[str | None] = mapped_column(String(7), nullable=True, default=None)  # "#rrggbb", lower case
    email_footer: Mapped[str | None] = mapped_column(String(200), nullable=True, default=None)  # one line, plain text
    theme: Mapped[str] = mapped_column(String(20), default="keevah", server_default="keevah")  # a key of services.themes
    accent_color: Mapped[str | None] = mapped_column(String(7), nullable=True, default=None)  # "#rrggbb", lower case
    sidebar_color: Mapped[str | None] = mapped_column(String(7), nullable=True, default=None)  # "#rrggbb", lower case
    font: Mapped[str] = mapped_column(String(24), default="fira_sans", server_default="fira_sans")  # themes.FONT_KEYS
    signin_welcome: Mapped[str | None] = mapped_column(String(120), nullable=True, default=None)  # set from PR 2

    # Who gets this organisation's call summaries.
    notification_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    email_trigger: Mapped[str] = mapped_column(String(32), default="all")  # "all" | "action_required"
    # Summary emails leave out the call transcript unless the organisation asks for it.
    email_include_transcript: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Email domains a scheduled report may be attached to (none: links only).
    report_attachment_domains: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    # No longer used: the email server is a platform setting (System page). Kept so nothing is lost.
    smtp_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    smtp_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    smtp_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    smtp_password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    smtp_from_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, default=True)

    is_active: Mapped[bool] = mapped_column(default=True)
    # Every erase (clear history, a caller erase) increases it; a background download compares it before it is
    # marked ready, so a file built from erased data is never handed out.
    report_epoch: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
