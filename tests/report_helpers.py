from datetime import UTC, date, datetime

from backend.models import CallLog
from backend.services import local_time
from backend.services.reports.registry import ReportContext
from backend.services.scope import OrgScope, resolve_scope
from tests.conftest import make_call_log

NOW = datetime(2026, 11, 24, 8, 0, tzinfo=UTC)  # Tuesday 24 Nov 2026, 08:00 UTC
TODAY = date(2026, 11, 24)
START, END = datetime(2026, 11, 18), datetime(2026, 11, 25)  # the default "last 7 days" in UTC
SUPPORT_DECLINED = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
SUPPORT_ACCEPTED = {**SUPPORT_DECLINED, "outcome": "accepted"}


def freeze(monkeypatch) -> None:
    monkeypatch.setattr(local_time, "_now", lambda: NOW)  # as tests/test_board.py:18


def report_call(db, tenant, **overrides) -> CallLog:
    return make_call_log(db, tenant, **{"started_at": datetime(2026, 11, 20, 10, 0), **overrides})


def scope_for(db, user, tenant=None) -> OrgScope:
    return resolve_scope(db, user, tenant.id if tenant else None, allow_platform=True)


def context(**overrides) -> ReportContext:
    return ReportContext(**{
        "organisation": "Test Corp", "generated_by": "Owner", "time_zone": "UTC", "today": TODAY,
        "department_labels": {"billing": "Billing", "support": "Support"}, "departments": ("billing", "support"),
        "organisation_count": None, "for_export": False, **overrides})
