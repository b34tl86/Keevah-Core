from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config import settings


BUSY_TIMEOUT_MS = 5000


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no timezone storage)."""
    return datetime.now(UTC).replace(tzinfo=None)


def _is_memory_url(url: str) -> bool:
    return url in ("sqlite://", "sqlite:///:memory:")


def get_engine(url: str) -> Engine:
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if _is_memory_url(url):
            # One shared connection so every session sees the same in-memory DB.
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            # Pins the 5-second wait Python's sqlite3 gives by default, so a later connect_args timeout cannot lower it.
            cur.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            if not _is_memory_url(url):
                cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

    return engine


engine = get_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def run_migrations(eng: Engine) -> None:
    """Run lightweight schema migrations for SQLite."""
    from sqlalchemy import text

    with eng.connect() as conn:
        result = conn.execute(text("PRAGMA table_info(tenants)")).fetchall()
        cols = {row[1] for row in result}
        if not cols:
            return

        call_log_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(call_logs)")).fetchall()}
        if call_log_cols and "end_reason" not in call_log_cols:
            conn.execute(text("ALTER TABLE call_logs ADD COLUMN end_reason VARCHAR(40)"))
            conn.commit()

        if "ai_voice" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN ai_voice VARCHAR(50) DEFAULT 'Aoede'"))
            conn.commit()
        if "notification_email" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN notification_email VARCHAR(254)"))
            conn.commit()
        if "email_trigger" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN email_trigger VARCHAR(32) DEFAULT 'all'"))
            conn.commit()
        if "smtp_host" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_host VARCHAR(255)"))
            conn.commit()
        if "smtp_port" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_port INTEGER"))
            conn.commit()
        if "smtp_username" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_username VARCHAR(255)"))
            conn.commit()
        if "smtp_password_enc" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_password_enc TEXT"))
            conn.commit()
        if "smtp_from_email" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_from_email VARCHAR(254)"))
            conn.commit()
        if "smtp_use_tls" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN smtp_use_tls BOOLEAN DEFAULT 1"))
            conn.commit()
        if "receptionist_name" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN receptionist_name VARCHAR(40)"))
            conn.commit()
        if "time_zone" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN time_zone VARCHAR(64) NOT NULL DEFAULT 'UTC'"))
            conn.commit()
        if "opening_hours" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN opening_hours JSON"))
            conn.commit()
        if "noise_reduction" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN noise_reduction BOOLEAN NOT NULL DEFAULT 1"))
            conn.commit()
        if "english_summaries" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN english_summaries BOOLEAN NOT NULL DEFAULT 1"))
            conn.commit()
        if "retention_days" not in cols:
            conn.execute(text("ALTER TABLE tenants ADD COLUMN retention_days INTEGER"))
            conn.commit()
        _ensure_column(conn, "tenants", "activity_view_days", "INTEGER DEFAULT 365")
        for column, default in (("ring_seconds", 25), ("max_call_minutes", 30),
                                ("silence_prompt_seconds", 15), ("silence_hangup_seconds", 30),
                                ("wait_amber_seconds", 30), ("wait_red_seconds", 60)):
            if column not in cols:
                conn.execute(text(f"ALTER TABLE tenants ADD COLUMN {column} INTEGER NOT NULL DEFAULT {default}"))
                conn.commit()

        # Account self-service: a phone number, and which device and address each sign-in came from.
        _ensure_column(conn, "users", "phone", "VARCHAR(32)")
        _ensure_column(conn, "users", "time_zone", "VARCHAR(64)")
        _ensure_column(conn, "user_sessions", "device_label", "VARCHAR(80)")
        _ensure_column(conn, "user_sessions", "ip", "VARCHAR(64)")
        # Group dashboard: whether an organisation's staff see server status.
        _ensure_column(conn, "tenants", "show_server_status", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "return_calls_enabled", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "return_calls_window_hours", "INTEGER NOT NULL DEFAULT 48")
        _ensure_column(conn, "tenants", "meetings_enabled", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "meetings_max_people", "INTEGER NOT NULL DEFAULT 6")
        _ensure_column(conn, "tenants", "meetings_notes_minutes", "INTEGER NOT NULL DEFAULT 60")
        _ensure_column(conn, "tenants", "call_recording_enabled", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "call_recording_keep_days", "INTEGER")
        _ensure_column(conn, "tenants", "call_recording_excluded_departments", "JSON NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "tenants", "call_recording_in_backups", "BOOLEAN NOT NULL DEFAULT 1")
        _ensure_column(conn, "call_logs", "return_call", "JSON")
        _ensure_column(conn, "call_logs", "return_call_matched", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "call_logs", "kind", "VARCHAR(10) NOT NULL DEFAULT 'call'")
        _ensure_column(conn, "call_logs", "meeting", "JSON")
        _ensure_column(conn, "tenants", "email_include_transcript", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "ai_notice_template", "TEXT")
        # Transfer options: per department, cold or warm and where the notes go; and a call's transfer attempts.
        _ensure_column(conn, "tenants", "department_options", "JSON NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "tenants", "staff_directory", "JSON NOT NULL DEFAULT '[]'")
        # Staff dialling out (2026-11-05).
        _ensure_column(conn, "tenants", "dial_out_enabled", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "outside_line_prefix", "VARCHAR(4) NOT NULL DEFAULT ''")
        _ensure_column(conn, "call_logs", "transfer_attempts", "JSON NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "call_tallies", "after_hours", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "call_logs", "returned_at", "DATETIME")
        _ensure_column(conn, "call_logs", "is_test", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "call_tallies", "rounded_minutes", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "knowledge_sources", "is_reading", "BOOLEAN NOT NULL DEFAULT 0")
        # Outage alerts: when a recovered check's good results were confirmed, for the 15-minute hold on "Resolved".
        _ensure_column(conn, "incidents", "steady_since", "DATETIME")
        # Invites by email.
        _ensure_column(conn, "users", "invite_sent_at", "DATETIME")
        _ensure_column(conn, "users", "invite_failed", "BOOLEAN NOT NULL DEFAULT 0")
        # People and permissions: an invited account with no password yet. (Memberships are a new table, from
        # create_all; services/membership_backfill.py moves people into them.)
        _ensure_column(conn, "users", "needs_password", "BOOLEAN NOT NULL DEFAULT 0")
        # Phone wiring for test calls and line alerts, each unique across organisations when set. (ALTER TABLE can't
        # add a UNIQUE column, so the index create_all makes for new databases is added here for existing ones.)
        for column in ("asterisk_trunk", "asterisk_context"):
            _ensure_column(conn, "tenants", column, "VARCHAR(64)")
            conn.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS ix_tenants_{column} ON tenants ({column})"))
            conn.commit()
        # Per-tenant switch for the AI notice; on by default, so existing organisations keep the disclosure they
        # already had.
        _ensure_column(conn, "tenants", "ai_notice_enabled", "BOOLEAN NOT NULL DEFAULT 1")
        # The AI receptionist's SIP extension on the PBX and its password, for the Asterisk configuration Keevah
        # writes from the dashboard.
        _ensure_column(conn, "tenants", "sip_extension", "VARCHAR(15)")
        _ensure_column(conn, "tenants", "sip_password_enc", "TEXT")
        # Callers who tried to get the receptionist's instructions out of it (issue #7): a flag Call logs can filter
        # on, and the caller's words, encrypted like the transcript.
        _ensure_column(conn, "call_logs", "flagged", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "call_logs", "security_flags", "TEXT")
        # Staff sending a live call to the fallback extension from the dashboard (issue #16); off until turned on.
        _ensure_column(conn, "tenants", "allow_live_transfer", "BOOLEAN NOT NULL DEFAULT 0")
        # The audit line's actor role at the time (people and permissions): a built-in's key or a custom role's name.
        # SQLite doesn't hold a VARCHAR to its length, so the wider model fits the existing column.
        _ensure_column(conn, "audit_events", "actor_role", "VARCHAR(80)")
        # Roles as data (issue #17): each membership's role row, and its own extension for Take call. The roles table
        # comes from create_all; services/roles.py seeds the built-ins and fills role_id in at start-up.
        _ensure_column(conn, "memberships", "role_id", "INTEGER REFERENCES roles(id)")
        _ensure_column(conn, "memberships", "extension", "VARCHAR(15)")
        # Per-person extra permissions (#60, #61): what one member holds beyond their role, as sorted names.
        _ensure_column(conn, "memberships", "extra_caps", "JSON NOT NULL DEFAULT '[]'")
        # Staff recognition (issue #28): how the PBX shows an extension, and what each call's caller ID matched.
        _ensure_column(conn, "tenants", "staff_extension_length", "INTEGER")
        _ensure_column(conn, "tenants", "staff_strip_prefixes", "JSON NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "tenants", "staff_match_caller_name", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "call_logs", "caller_id_name", "VARCHAR(80)")
        _ensure_column(conn, "call_logs", "caller_say_as", "VARCHAR(60)")
        _ensure_column(conn, "call_logs", "staff_match", "VARCHAR(20)")
        _ensure_column(conn, "call_logs", "staff_match_names", "JSON")
        _ensure_column(conn, "call_logs", "staff_match_rule", "VARCHAR(20)")
        # Waiting audio (issue #27): each organisation's choice, and what a test call plays (its uploads are a new
        # table, from create_all).
        _ensure_column(conn, "tenants", "waiting_audio", "JSON")
        _ensure_column(conn, "test_calls", "purpose", "VARCHAR(16)")
        _ensure_column(conn, "test_calls", "department", "VARCHAR(50)")
        # View text, and pages that look built by JavaScript (issue #29): what each page read, encrypted like chunks.
        _ensure_column(conn, "knowledge_pages", "text", "TEXT")
        _ensure_column(conn, "knowledge_pages", "warning", "VARCHAR(500)")
        # Spam and robocall blocking (issue #35): what blocked callers get, likely spam on a call, and blocked calls
        # counted apart from usage (the block lists are a new table, from create_all).
        _ensure_column(conn, "tenants", "call_blocking", "JSON")
        _ensure_column(conn, "call_logs", "spam_reason", "VARCHAR(20)")
        _ensure_column(conn, "call_tallies", "blocked", "INTEGER NOT NULL DEFAULT 0")
        # Frustrated callers (issue #42): the organisation's switch and what Keeva does, and each call's flag.
        _ensure_column(conn, "tenants", "frustration_detection", "BOOLEAN NOT NULL DEFAULT 1")
        _ensure_column(conn, "tenants", "frustration_action", "VARCHAR(16) NOT NULL DEFAULT 'offer'")
        _ensure_column(conn, "call_logs", "needs_attention", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "press_zero_enabled", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "after_hours_press_zero_department", "VARCHAR(50)")
        _ensure_column(conn, "call_logs", "attention_reason", "TEXT")
        # Returning callers (issue #41): the organisation's switches, and where each contact came from. Contacts saved
        # before then that staff have dialled are marked Dial-out; the rest were added by an admin.
        _ensure_column(conn, "tenants", "recognise_callers", "BOOLEAN NOT NULL DEFAULT 1")
        _ensure_column(conn, "tenants", "recognise_landline_callers", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "contacts", "shared_number", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "contacts", "shared_names", "JSON")
        _ensure_column(conn, "call_logs", "caller_line_type", "VARCHAR(16)")
        _ensure_column(conn, "call_logs", "caller_recognition", "VARCHAR(24)")
        _ensure_column(conn, "tenants", "recognise_days", "INTEGER NOT NULL DEFAULT 30")
        _ensure_column(conn, "tenants", "save_caller_contacts", "BOOLEAN NOT NULL DEFAULT 1")
        _ensure_column(conn, "tenants", "country_code", "VARCHAR(3) NOT NULL DEFAULT '971'")
        _ensure_column(conn, "tenants", "report_epoch", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "appointments_enabled", "BOOLEAN NOT NULL DEFAULT 1")
        _ensure_column(conn, "tenants", "branding_allowed", "BOOLEAN NOT NULL DEFAULT 0")
        _ensure_column(conn, "tenants", "brand_color", "VARCHAR(7)")
        _ensure_column(conn, "tenants", "email_footer", "VARCHAR(200)")
        # Themes (#22): the theme, the accent and sidebar colours, the typeface, and the sign-in welcome line (set from PR 2).
        _ensure_column(conn, "tenants", "theme", "VARCHAR(20) NOT NULL DEFAULT 'keevah'")
        _ensure_column(conn, "tenants", "accent_color", "VARCHAR(7)")
        _ensure_column(conn, "tenants", "sidebar_color", "VARCHAR(7)")
        _ensure_column(conn, "tenants", "font", "VARCHAR(24) NOT NULL DEFAULT 'fira_sans'")
        _ensure_column(conn, "tenants", "signin_welcome", "VARCHAR(120)")
        # Who on the staff directory a call can be emailed to: "domains", v1.23.0's rule, until an admin changes it.
        _ensure_column(conn, "tenants", "staff_share_mode", "VARCHAR(10) NOT NULL DEFAULT 'domains'")
        # Transcripts to staff-directory people: off for every organisation, existing ones included.
        _ensure_column(conn, "tenants", "staff_transcripts", "BOOLEAN NOT NULL DEFAULT 0")
        contact_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(contacts)")).fetchall()}
        if contact_cols and "source" not in contact_cols:
            _ensure_column(conn, "contacts", "source", "VARCHAR(10) NOT NULL DEFAULT 'admin'")
            conn.execute(text("UPDATE contacts SET source = 'dial_out' WHERE times_dialled > 0"))
            conn.commit()
        _ensure_column(conn, "contacts", "last_called_at", "DATETIME")
        _ensure_column(conn, "contacts", "times_called", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "contacts", "suggested_name", "VARCHAR(80)")
        _ensure_column(conn, "contacts", "dismissed_name", "VARCHAR(80)")
        _ensure_column(conn, "contacts", "other_numbers", "JSON")
        # Contacts kept permanently, and more details (#68). Contacts someone added or dialled before then are kept;
        # ones saved from a call are not, until a person keeps them.
        had_kept = "kept" in {row[1] for row in conn.execute(text("PRAGMA table_info(contacts)")).fetchall()}
        _ensure_column(conn, "contacts", "kept", "BOOLEAN NOT NULL DEFAULT 0")
        if contact_cols and not had_kept:
            conn.execute(text("UPDATE contacts SET kept = 1 WHERE source != 'call'"))
            conn.commit()
        for column, ddl in (("company", "VARCHAR(120)"), ("email", "VARCHAR(254)"), ("job_title", "VARCHAR(120)"),
                            ("notes", "VARCHAR(1000)"), ("say_as", "VARCHAR(60)"),
                            ("suggested_say_as", "VARCHAR(60)"), ("dismissed_say_as", "VARCHAR(60)"),
                            ("number_labels", "JSON")):
            _ensure_column(conn, "contacts", column, ddl)
        # Reports: domains a scheduled report may be attached to (none: links only).
        _ensure_column(conn, "tenants", "report_attachment_domains", "JSON NOT NULL DEFAULT '[]'")
        # Reports: a custom report template's definition (Project 5); none for a ready-made report.
        _ensure_column(conn, "report_templates", "definition", "JSON")
        # Reports: the facts every report reads off a call, and the indexes its queries use.
        for column, ddl in (("department", "VARCHAR(64)"), ("put_through_to", "VARCHAR(120)"),
                            ("transfer_wait_seconds", "INTEGER"), ("after_hours", "BOOLEAN")):
            _ensure_column(conn, "call_logs", column, ddl)
        # The caller's number in one form; filled and indexed later, in batches, by the caller-number job.
        _ensure_column(conn, "call_logs", "caller_e164", "VARCHAR(16)")
        _ensure_column(conn, "call_logs", "languages", "JSON")
        for column, ddl in (("recording_name", "VARCHAR(64)"), ("recording_seconds", "INTEGER"),
                            ("recording_note", "VARCHAR(120)")):
            _ensure_column(conn, "call_logs", column, ddl)
        # A table that isn't there yet comes from create_all, indexes included.
        has_calls = conn.execute(text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'call_logs'")).first()
        for name, cols in (("ix_call_logs_tenant_started", "tenant_id, started_at"),
                           ("ix_call_logs_tenant_department", "tenant_id, department"),
                           ("ix_call_logs_tenant_disposition", "tenant_id, disposition"),
                           ("ix_call_logs_return_call_matched", "return_call_matched"),
                           ("ix_call_logs_kind", "kind")) if has_calls else ():
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON call_logs ({cols})"))
        has_audit = conn.execute(text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'audit_events'")).first()
        if has_audit:
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_audit_events_tenant_target ON audit_events (tenant_id, target_type, target_id)"))
        conn.commit()


def _ensure_column(conn, table: str, column: str, ddl: str) -> None:
    """Add `column` to an existing `table` when it's missing. New tables come from create_all instead."""
    from sqlalchemy import text

    existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
    if existing and column not in existing:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        conn.commit()


def get_session() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
