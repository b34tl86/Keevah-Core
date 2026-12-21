"""The types a person filters the audit log by, each a set of action names.

A pattern ending in "." is a prefix ("auth." is every auth line); "reports.export_" is also a prefix; anything
else is one exact action."""
from sqlalchemy import ColumnElement, false, or_

from backend.models import AuditEvent

GROUPS: dict[str, tuple[str, ...]] = {
    "signins": ("auth.",),
    "calls": (
        "call_logs.viewed", "call_logs.transcript_viewed", "call_logs.message_returned",
        "call_logs.message_unreturned", "recording.played", "recording.downloaded", "recording.deleted",
        "live_call.", "call.", "message.taken", "meetings.started", "meetings.ended", "meetings.person_added",
        "meetings.person_dropped", "reports.caller_history_viewed",
    ),
    "messages": (
        "call_logs.email_sent", "call_logs.email_failed", "call_logs.email_not_sent", "call_logs.email_resent",
        "call_logs.shared", "meetings.notes_sent",
    ),
    "exports": (
        "call_logs.exported", "reports.exported", "reports.export_", "usage.exported", "caller_data.exported",
        "audit.exported",
    ),
    "users": ("user.", "role."),
    "settings": (
        "settings.", "tenant.", "branding.", "staff.", "contacts.", "contact.", "knowledge.", "waiting_audio.",
        "recording.settings_changed", "appointments.settings_updated", "calendar.", "webhook.", "api_token.",
        "call_block.", "department.",
    ),
}

# The earlier category keys still work: each is a plain prefix.
LEGACY_CATEGORIES = ("auth", "user", "call_logs", "settings", "tenant", "reports")


def _pattern(pattern: str) -> ColumnElement[bool]:
    if pattern.endswith((".", "_")):
        return AuditEvent.action.startswith(pattern, autoescape=True)
    return AuditEvent.action == pattern


def clause(group: str) -> ColumnElement[bool]:
    """The lines of one type (or of an old category key); nothing for a name that is neither."""
    if group in GROUPS:
        return or_(*(_pattern(p) for p in GROUPS[group]))
    if group in LEGACY_CATEGORIES:
        return AuditEvent.action.startswith(f"{group}.", autoescape=True)
    return false()


def group_of(action: str) -> str:
    """The type an action belongs to ("" when it is in none), for the CSV's type column."""
    for name, patterns in GROUPS.items():
        for p in patterns:
            if action.startswith(p) if p.endswith((".", "_")) else action == p:
                return name
    return ""
