from datetime import UTC, date, datetime, timedelta

from backend.models import CallLog, ReportTemplate, ReportTemplateShare
from backend.services import local_time, roles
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


def make_template(db, user, tenant, *, report_key="call_detail", filters=None, role_ids=(), departments=(),
                  name="Weekly calls", definition=None) -> ReportTemplate:
    """A saved template owned by `user` in `tenant`; tenant None makes an operator's all-organisations one."""
    membership = next((m for m in user.memberships if tenant is not None and m.tenant_id == tenant.id), None)
    row = ReportTemplate(
        tenant_id=tenant.id if tenant else None, owner_user_id=user.id,
        owner_membership_id=membership.id if membership else None, name=name, report_key=report_key,
        filters=filters or {}, definition=definition,
        shares=[*(ReportTemplateShare(role_id=r) for r in role_ids),
                *(ReportTemplateShare(department=d) for d in departments)])
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def manager_role(db) -> int:
    return roles.builtin(db, "manager").id


def make_export(db, user, tenant, **overrides):
    """A pending Call detail xlsx download asked for by `user` in `tenant` (membership None for an operator)."""
    import uuid

    from backend.models import ReportExport
    from backend.schemas.reports import ReportRequest
    from backend.services.reports import exports

    membership = next((m for m in user.memberships if m.tenant_id == tenant.id), None)
    row = ReportExport(**{
        "public_id": exports.new_public_id(), "tenant_id": tenant.id, "user_id": user.id,
        "membership_id": membership.id if membership else None, "report_key": "call_detail", "fmt": "xlsx",
        "request_json": ReportRequest().model_dump_json(), "request_hash": uuid.uuid4().hex,
        "fingerprint": exports.scope_fingerprint(scope_for(db, user, tenant)), "period_start": datetime(2026, 11, 18),
        **overrides})
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def make_ready_export(db, user, tenant, data=b"PK\x03\x04 a workbook", **overrides):
    """A finished download with its file on disk. Made an hour ago, so a sweep never forgets it as older than 7 days."""
    import uuid

    from backend.database import utcnow
    from backend.services.reports import exports

    job = make_export(db, user, tenant, **{
        "status": "ready", "file_name": uuid.uuid4().hex + ".xlsx", "rows": 3,
        "created_at": utcnow() - timedelta(hours=1), "finished_at": utcnow(),
        "expires_at": utcnow() + timedelta(hours=24), **overrides})
    exports.file_path(job).write_bytes(data)
    return job


def audit_lines(db, action):
    """The audit lines with this action, oldest first."""
    from sqlalchemy import select

    from backend.models import AuditEvent

    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)))


def numbers_ready(db) -> None:
    """Every call's caller number filled, as the timed job leaves it, so caller reports can run."""
    from backend.services import caller_numbers

    while not caller_numbers.backfill_batch(db):
        pass
