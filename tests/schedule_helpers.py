"""Builders for scheduled report emails (Project 3)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import select

from backend.models import AuditEvent, ReportSchedule, ReportScheduleRecipient, User
from tests import report_helpers

DUE = datetime(2026, 11, 24, 4, 0)


def make_template(db, tenant, owner, *, share_departments=(), **kw):
    return report_helpers.make_template(db, owner, tenant, departments=share_departments, **kw)


def make_schedule(db, template, owner: User, recipients: list[User], **fields) -> ReportSchedule:
    """A daily 07:00 schedule on `template`, owned by `owner` (an operator has no membership), due at `next_run_at`
    (default 24 Nov 2026 04:00)."""
    tenant_id = template.tenant_id
    membership = lambda user: next((m for m in user.memberships if m.tenant_id == tenant_id), None)
    own = membership(owner)
    # A schedule a route deleted in its own session stays in this one, and SQLite gives its id to the next row
    kept = set(db.scalars(select(ReportSchedule.id)))
    for stale in [o for o in db.identity_map.values() if isinstance(o, ReportSchedule) and o.id not in kept]:
        db.expunge(stale)
    row = ReportSchedule(**{
        "tenant_id": tenant_id, "template_id": template.id, "owner_user_id": owner.id,
        "owner_membership_id": own.id if own else None, "every": "day", "at": "07:00",
        "template_version": template.version, "next_run_at": DUE, **fields})
    db.add(row)
    db.flush()
    db.add_all(ReportScheduleRecipient(tenant_id=tenant_id, schedule_id=row.id, membership_id=membership(u).id)
               for u in recipients)
    db.commit()
    db.refresh(row)
    return row


def build_org(db, tenant, owner) -> SimpleNamespace:
    """The dispatch tests' organisation: `tenant` in Asia/Dubai, a Call detail template of yesterday owned by `owner`
    and shared with billing, and a daily 08:00 schedule of it to the owner, due 24 Nov 2026 04:00 UTC."""
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    template = make_template(db, tenant, owner, share_departments=["billing"], filters={"range": "yesterday"})
    schedule = make_schedule(db, template, owner, [owner], at="08:00", next_run_at=DUE)
    return SimpleNamespace(tenant=tenant, owner=owner, template=template, schedule=schedule)


def apply_change(db, member: User, change: str) -> None:
    """Take something away from `member`'s only membership, or from their account."""
    from backend.services import roles

    m = member.memberships[0]
    if change == "membership_off":
        m.is_active = False
    elif change == "account_off":
        member.is_active = False
    elif change == "role_staff":
        roles.assign(m, roles.builtin(db, "staff"))
    elif change == "export_off_attachment":
        roles.assign(m, roles.builtin(db, "manager"))
        m.can_export = False
    elif change == "share_lost_with_others":
        roles.assign(m, roles.builtin(db, "manager"))  # keeps reports.schedule, has no reports.share
    else:
        raise ValueError(change)
    db.commit()


def last_audit(db, action) -> AuditEvent:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())
                      .limit(1)).one()


def scope_of(db, user: User, tenant):
    """The person's scope in `tenant`, as a route resolves it."""
    from backend.services.scope import resolve_scope

    return resolve_scope(db, user, tenant.id)


def mid(user: User, tenant=None) -> int:
    """The person's membership id: in `tenant`, or their only one."""
    return next(m for m in user.memberships if tenant is None or m.tenant_id == tenant.id).id


# --- sending (Task 8)
def one(mail: list[dict], to: str) -> dict:
    """The one email sent to `to`."""
    [email] = [m for m in mail if m["to"] == to]
    return email


def _lines(org, action: str) -> list[AuditEvent]:
    return list(org.db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)))


def sent_line(org, to: str) -> AuditEvent:
    """The sent line of the member at `to`: found by their membership id, as the line holds no address."""
    from backend.models import Membership

    membership_id = org.db.scalar(select(Membership.id).join(User, Membership.user_id == User.id)
                                  .where(User.email == to, Membership.tenant_id == org.tenant.id))
    [line] = [l for l in _lines(org, "reports.schedule_sent") if l.details.get("recipient") == membership_id]
    return line


def skipped_line(org, membership_id: int) -> AuditEvent:
    [line] = [l for l in _lines(org, "reports.schedule_skipped") if l.details.get("recipient") == membership_id]
    return line


def latest_run(db):
    from backend.models import ReportScheduleRun

    return db.scalars(select(ReportScheduleRun).order_by(ReportScheduleRun.id.desc()).limit(1)
                      .execution_options(populate_existing=True)).one()


def erase_now(engine, tenant_id: int) -> bool:
    """An erase somewhere else: the organisation's report epoch goes up, in its own session, committed."""
    from sqlalchemy.orm import Session

    from backend.services.reports import epoch

    with Session(engine) as other:
        epoch.bump(other, tenant_id)
        other.commit()
    return True


class CountingExecutor(ThreadPoolExecutor):
    """Counts the work handed to it."""

    def __init__(self):
        super().__init__(max_workers=1)
        self.submitted = 0

    def submit(self, *args, **kwargs):
        self.submitted += 1
        return super().submit(*args, **kwargs)
