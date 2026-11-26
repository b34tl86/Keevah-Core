"""Builders for scheduled report emails (Project 3)."""
from datetime import datetime

from backend.models import ReportSchedule, ReportScheduleRecipient, User
from tests import report_helpers

DUE = datetime(2026, 11, 24, 4, 0)


def make_template(db, tenant, owner, *, share_departments=(), **kw):
    return report_helpers.make_template(db, owner, tenant, departments=share_departments, **kw)


def make_schedule(db, template, owner: User, recipients: list[User], **fields) -> ReportSchedule:
    """A daily 07:00 schedule on `template`, owned by `owner`, due at `next_run_at` (default 24 Nov 2026 04:00)."""
    tenant_id = template.tenant_id
    membership = lambda user: next(m for m in user.memberships if m.tenant_id == tenant_id)  # noqa: E731
    row = ReportSchedule(**{
        "tenant_id": tenant_id, "template_id": template.id, "owner_user_id": owner.id,
        "owner_membership_id": membership(owner).id, "every": "day", "at": "07:00",
        "template_version": template.version, "next_run_at": DUE, **fields})
    db.add(row)
    db.flush()
    db.add_all(ReportScheduleRecipient(tenant_id=tenant_id, schedule_id=row.id, membership_id=membership(u).id)
               for u in recipients)
    db.commit()
    db.refresh(row)
    return row


def scope_of(db, user: User, tenant):
    """The person's scope in `tenant`, as a route resolves it."""
    from backend.services.scope import resolve_scope

    return resolve_scope(db, user, tenant.id)


def mid(user: User, tenant=None) -> int:
    """The person's membership id: in `tenant`, or their only one."""
    return next(m for m in user.memberships if tenant is None or m.tenant_id == tenant.id).id
