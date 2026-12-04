"""The custom report builder's field catalogue: the call fields a custom report may show, group, sort and total, and
who may see each. Phase 1's Call detail columns and nothing more: transcripts, voicemail messages, security flags and
attention reasons stay out."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sqlalchemy import ColumnElement

from backend.models import CallLog
from backend.permissions import Cap

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

Kind = Literal["text", "int", "percent", "duration", "datetime", "bool"]  # Column.kind's values
# "number" goes through filters.shown_number; "name" through filters.shown_name (a name may hold a number);
# "person" through filters.person_cell; "department" and "outcome" as Call detail shows them.
Display = Literal["plain", "outcome", "department", "person", "number", "name"]

MAX_COLUMNS = 30
MAX_LABEL = 60
ENCRYPTED_ROW_LIMIT = 5_000  # rows of a download with a summary or action items column, each decrypted
HOUR_GROUP_DAYS = 31
# The saved definition's json.dumps size. Non-ASCII is escaped (an Arabic letter counts six bytes): a byte budget.
DEFINITION_BYTES = 16_384


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: Kind
    source: str  # the CallLog attribute it reads
    display: Display = "plain"
    sortable: bool = True
    aggregate: Literal["sum", "count_true"] | None = None
    encrypted: bool = False
    maskable: bool = False  # shown masked while numbers are masked, so a sort on it falls back to newest first
    cap: Cap | None = None

    def expression(self) -> ColumnElement:
        if self.key == "spam":
            return CallLog.spam_reason.is_not(None)
        return getattr(CallLog, self.source)


_FIELDS = (
    Field("started_at", "Date and time", "datetime", "started_at"),
    Field("caller_id", "Caller number", "text", "caller_id", display="number", maskable=True),
    Field("caller_name", "Caller name", "text", "caller_name", display="name", maskable=True),
    Field("caller_company", "Company", "text", "caller_company", display="name", maskable=True),
    Field("reference_number", "Reference", "text", "reference_number"),
    Field("intent_detected", "Reason for calling", "text", "intent_detected"),
    Field("disposition", "Outcome", "text", "disposition", display="outcome"),
    Field("duration_seconds", "Length", "duration", "duration_seconds", aggregate="sum"),
    Field("department", "Department", "text", "department", display="department"),
    Field("put_through_to", "Put through to", "text", "put_through_to", display="person"),
    Field("transferred_to_extension", "Extension", "text", "transferred_to_extension"),
    Field("transfer_warm", "Warm", "bool", "transfer_warm", aggregate="count_true"),
    Field("transfer_wait_seconds", "Wait", "duration", "transfer_wait_seconds", aggregate="sum"),
    Field("after_hours", "After hours", "bool", "after_hours", aggregate="count_true"),
    Field("callback_number", "Callback number", "text", "callback_number", display="number", maskable=True),
    Field("returned_at", "Returned", "datetime", "returned_at"),
    Field("is_test", "Test call", "bool", "is_test", aggregate="count_true"),
    Field("flagged", "Asked for instructions", "bool", "flagged", aggregate="count_true"),
    Field("needs_attention", "Needs attention", "bool", "needs_attention", aggregate="count_true"),
    Field("spam", "Likely spam", "bool", "spam_reason", aggregate="count_true"),
    Field("ai_summary", "Summary", "text", "ai_summary", sortable=False, encrypted=True, cap=Cap.CALLS_VIEW),
    Field("action_items", "Action items", "text", "action_items", sortable=False, encrypted=True,
          cap=Cap.CALLS_VIEW),
)
FIELDS: dict[str, Field] = {f.key: f for f in _FIELDS}


def allowed(field: Field, scope: OrgScope) -> bool:
    """Whether this person may see the field: the call log's rule for summaries and action items."""
    return field.cap is None or scope.can(field.cap)
