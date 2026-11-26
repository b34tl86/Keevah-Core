"""Scheduled report emails: when one runs, which days each run covers, and who may schedule what, to whom.

The time logic is pure: times in and out are naive UTC, as the database stores them, and the zone comes from the
tenant passed in, so a change of the organisation's zone takes effect on the next call.

The rules: a schedule is only ever reached through its owner (_own_query), its template only through
visible_template, and its recipients are usable members of the template's organisation, held as membership ids, so
an address always comes from the user record. Audit lines hold ids and keys only.
"""
from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from fastapi import HTTPException, status
from sqlalchemy import Select, func, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import (
    AuditEvent,
    Membership,
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
    ReportTemplate,
    Tenant,
    User,
)
from backend.permissions import Cap
from backend.schemas.report_schedules import (
    RecipientOptions,
    RecipientOut,
    RunOut,
    ScheduleChange,
    ScheduleCreate,
    ScheduleOut,
)
from backend.schemas.reports import Period, ReportFilters
from backend.services import audit_service, local_time
from backend.services.reports import templates
from backend.services.reports.filters import resolve_period
from backend.services.scope import OrgScope, resolve_scope

RANGE_NEEDS_MONTHLY = frozenset({"this_month", "last_month"})
_SEARCH_DAYS = 400


def next_run(schedule, tenant, after: datetime) -> datetime:
    """The first planned run strictly after `after`. A month day the month lacks (31 in April) is skipped."""
    tz = local_time.zone(tenant.time_zone or "UTC")
    hour, minute = map(int, schedule.at.split(":"))
    day = after.replace(tzinfo=UTC).astimezone(tz).date()
    for _ in range(_SEARCH_DAYS):
        if (schedule.every == "day" or (schedule.every == "week" and day.weekday() == schedule.weekday)
                or (schedule.every == "month" and day.day == schedule.monthday)):
            # fold=0: a time the clocks skip is taken as written in the old offset; a repeated one is the first.
            # Compared in UTC, because Python ignores fold when comparing two times in the same zone.
            candidate = datetime.combine(day, time(hour, minute), tzinfo=tz).astimezone(UTC).replace(tzinfo=None)
            if candidate > after:
                return candidate
        day += timedelta(days=1)
    raise ValueError("No run found in the next 400 days")


def latest_due(schedule, tenant, now: datetime) -> datetime:
    """The last planned time at or before `now`, walking on from schedule.next_run_at. Missed slots are not replayed."""
    due = schedule.next_run_at
    for _ in range(_SEARCH_DAYS):
        following = next_run(schedule, tenant, due)
        if following > now:
            break
        due = following
    return due


def period_for(filters: ReportFilters, tenant, intended: datetime) -> Period:
    """The template's relative range, on the local date of the time the run was meant for."""
    zone = tenant.time_zone or "UTC"
    local_day = intended.replace(tzinfo=UTC).astimezone(local_time.zone(zone)).date()
    return resolve_period(filters, zone, local_day)


def range_problem(filters: ReportFilters, every: str) -> str | None:
    if filters.range == "custom":
        return "Templates with fixed dates can't be scheduled. Choose a date range like Last 7 days."
    if filters.range in RANGE_NEEDS_MONTHLY and every != "month":
        return "A report on this month or last month can only be sent monthly."
    return None


# --- who may schedule what, to whom (Task 4)
PAUSE_REASONS: tuple[str, ...] = ("by_owner", "owner_access", "template_hidden", "template_changed",
                                  "missing_department", "unreadable", "range", "failures", "no_recipients")
MAX_PER_ORG = 20
MAX_PER_OWNER = 10
SEND_NOW_PER_HOUR = 3
SEND_NOW_PER_OWNER_HOUR = 10

SCHEDULE_NOT_FOUND = "Schedule not found"
CANT_SCHEDULE = "You can't schedule reports."
CHOOSE_ORGANISATION = "Choose one organisation to schedule a report."
ATTACHMENTS_NEED_EXPORT = "Attachments need Download reports."
ATTACHMENTS_NEED_DOMAINS = ("Attachments need allowed email domains. An Owner or Admin sets them under "
                            "Settings → Email summaries.")
CHOOSE_SOMEONE = "Choose at least one person."
CHOOSE_MEMBERS = "Choose people from this organisation."  # the same whether the id exists elsewhere or not
OTHERS_NEED_SHARE = "Sending it to others needs Share report templates."
CANT_OPEN = "{name} can't open this template. Share it with them first."
OWNER_FULL = f"You have {MAX_PER_OWNER} schedules, the most one person can have."
ORG_FULL = f"This organisation has {MAX_PER_ORG} schedules, the most it can have."
RESUME_FIRST = "Resume the schedule first."
SEND_NOW_BUSY = f"Send now works {SEND_NOW_PER_HOUR} times an hour for each schedule. Try again later."
SEND_NOW_OWNER_BUSY = f"Send now works {SEND_NOW_PER_OWNER_HOUR} times an hour across your schedules. Try again later."
SEND_REQUESTED = "reports.schedule_send_requested"


def _own_query(scope: OrgScope) -> Select:
    """The person's own schedules here: the only place that rule is written. An operator's have no membership."""
    membership = (ReportSchedule.owner_membership_id.is_(None) if scope.membership_id is None
                  else ReportSchedule.owner_membership_id == scope.membership_id)
    return select(ReportSchedule).where(ReportSchedule.tenant_id == scope.tenant_id,
                                        ReportSchedule.owner_user_id == scope.user.id, membership)


def own_schedule(db: Session, scope: OrgScope, schedule_id: int) -> ReportSchedule:
    schedule = db.scalar(_own_query(scope).where(ReportSchedule.id == schedule_id))
    if schedule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, SCHEDULE_NOT_FOUND)
    return schedule


def list_own(db: Session, scope: OrgScope, template_id: int | None) -> list[ReportSchedule]:
    query = _own_query(scope)
    if template_id is not None:
        query = query.where(ReportSchedule.template_id == template_id)
    return list(db.scalars(query.order_by(ReportSchedule.id)))


def _usable_members(db: Session, tenant_id: int | None, ids: list[int] | None = None) -> list[tuple[Membership, User]]:
    """The organisation's members who can sign in now: switched on, invite accepted, account on (as call_logs'
    _members). Narrowed to `ids` when given."""
    query = (select(Membership, User).join(User, Membership.user_id == User.id)
             .where(Membership.tenant_id == tenant_id, Membership.is_active.is_(True),
                    Membership.accepted_at.is_not(None), User.is_active.is_(True)))
    if ids is not None:
        query = query.where(Membership.id.in_(ids))
    return [(m, u) for m, u in db.execute(query).all()]


def _name(user: User) -> str:
    return user.full_name or user.email


def can_open(db: Session, membership: Membership, template: ReportTemplate) -> bool:
    """Whether this member, in their own scope for that same membership, holds reports.view and sees the template."""
    try:
        scope = resolve_scope(db, membership.user, membership.tenant_id)
        if scope.membership_id != membership.id or not scope.can(Cap.REPORTS_VIEW):
            return False
        templates.visible_template(db, scope, template.id)
    except HTTPException:
        return False
    return True


def _check_owner(db: Session, scope: OrgScope, template: ReportTemplate, every: str, delivery: str) -> None:
    """Steps 0 to 5: the scheduler may schedule, here, this template, over this range, delivered this way."""
    if not (scope.can(Cap.REPORTS_VIEW) and scope.can(Cap.REPORTS_SCHEDULE)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANT_SCHEDULE)
    if scope.tenant is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CHOOSE_ORGANISATION)
    if template.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, templates.TEMPLATE_NOT_FOUND)
    try:
        filters = templates.load_filters(template)  # Unreadable before any range check (T5)
    except templates.TemplateRefused as refused:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, refused.detail) from None
    problem = range_problem(filters, every)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    try:
        templates.template_request(db, scope, template, 1, template.sort, template.desc)
    except templates.TemplateRefused as refused:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, refused.detail) from None
    if delivery == "attachment":
        if not scope.can(Cap.REPORTS_EXPORT):
            raise HTTPException(status.HTTP_403_FORBIDDEN, ATTACHMENTS_NEED_EXPORT)
        if not scope.tenant.report_attachment_domains:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, ATTACHMENTS_NEED_DOMAINS)


def _check_share(scope: OrgScope, memberships: list[Membership]) -> None:
    """Step 7: sending to anyone but yourself needs reports.share."""
    if any(m.id != scope.membership_id for m in memberships) and not scope.can(Cap.REPORTS_SHARE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, OTHERS_NEED_SHARE)


def check_change(db: Session, scope: OrgScope, template: ReportTemplate, body: ScheduleChange) -> list[Membership]:
    """Every rule but the caps, in order, stopping at the first problem. Returns the recipients' memberships, without
    duplicates, in the order given."""
    _check_owner(db, scope, template, body.every, body.delivery)
    ids = list(dict.fromkeys(body.recipients))
    if not ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CHOOSE_SOMEONE)
    found = {m.id: (m, u) for m, u in _usable_members(db, scope.tenant_id, ids)}
    if any(i not in found for i in ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CHOOSE_MEMBERS)
    people = [found[i] for i in ids]
    _check_share(scope, [m for m, _ in people])
    for membership, user in people:
        if not can_open(db, membership, template):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CANT_OPEN.format(name=_name(user)))
    return [m for m, _ in people]


def _fresh_version(db: Session, template: ReportTemplate) -> int:
    """The template's version as the database holds it now, never a stale attribute (T6)."""
    return db.scalar(select(ReportTemplate.version).where(ReportTemplate.id == template.id))


def _audit(db: Session, scope: OrgScope, action: str, schedule: ReportSchedule, details: dict) -> None:
    audit_service.record_in(db, scope, action, target_type="report_schedule", target_id=schedule.id,
                            details=details)


def _write(db: Session, scope: OrgScope, schedule: ReportSchedule, template: ReportTemplate, body: ScheduleChange,
           people: list[Membership], action: str) -> ReportSchedule:
    for field in ("every", "at", "weekday", "monthday", "delivery", "format"):
        setattr(schedule, field, getattr(body, field))
    schedule.template_version = _fresh_version(db, template)
    if schedule.status == "active":
        schedule.next_run_at = next_run(schedule, scope.tenant, utcnow())
    if schedule.id is None:
        db.add(schedule)
        db.flush()
    else:
        db.execute(sql_delete(ReportScheduleRecipient).where(ReportScheduleRecipient.schedule_id == schedule.id))
    db.add_all(ReportScheduleRecipient(tenant_id=schedule.tenant_id, schedule_id=schedule.id, membership_id=m.id)
               for m in people)
    _audit(db, scope, action, schedule, {
        "template_id": template.id, "every": body.every, "at": body.at, "weekday": body.weekday,
        "monthday": body.monthday, "delivery": body.delivery, "format": body.format,
        "recipients": [m.id for m in people]})
    db.commit()
    db.refresh(schedule)
    return schedule


def _count(db: Session, query: Select) -> int:
    return db.scalar(select(func.count()).select_from(query.subquery()))


def create(db: Session, scope: OrgScope, body: ScheduleCreate) -> ReportSchedule:
    template = templates.visible_template(db, scope, body.template_id)
    people = check_change(db, scope, template, body)
    if _count(db, _own_query(scope)) >= MAX_PER_OWNER:
        raise HTTPException(status.HTTP_409_CONFLICT, OWNER_FULL)
    if _count(db, select(ReportSchedule.id).where(ReportSchedule.tenant_id == scope.tenant_id)) >= MAX_PER_ORG:
        raise HTTPException(status.HTTP_409_CONFLICT, ORG_FULL)
    schedule = ReportSchedule(tenant_id=scope.tenant_id, template_id=template.id, owner_user_id=scope.user.id,
                              owner_membership_id=scope.membership_id, status="active")
    return _write(db, scope, schedule, template, body, people, "reports.schedule_created")


def change(db: Session, scope: OrgScope, schedule: ReportSchedule, body: ScheduleChange) -> ReportSchedule:
    """The owner's own change: it also confirms the template's current version (T6). A paused schedule stays paused."""
    template = templates.visible_template(db, scope, schedule.template_id)
    people = check_change(db, scope, template, body)
    return _write(db, scope, schedule, template, body, people, "reports.schedule_changed")


def pause(db: Session, schedule: ReportSchedule, reason: str, *, actor: User, actor_role: str) -> None:
    """Stop it until its owner resumes it. Doesn't commit: the caller commits it with whatever caused it."""
    if reason not in PAUSE_REASONS:
        raise ValueError(f"Unknown pause reason {reason!r}")
    schedule.status, schedule.paused_reason, schedule.next_run_at = "paused", reason, None
    audit_service.record(db, "reports.schedule_paused", tenant_id=schedule.tenant_id, actor=actor,
                         actor_role=actor_role, target_type="report_schedule", target_id=schedule.id,
                         details={"template_id": schedule.template_id, "reason": reason})


def _recipient_memberships(db: Session, schedule: ReportSchedule) -> list[Membership]:
    return list(db.scalars(select(Membership).join(ReportScheduleRecipient,
                                                   ReportScheduleRecipient.membership_id == Membership.id)
                           .where(ReportScheduleRecipient.schedule_id == schedule.id).order_by(Membership.id)))


def resume(db: Session, scope: OrgScope, schedule: ReportSchedule, now: datetime) -> ReportSchedule:
    """The owner-side rules again, against the stored recipients. The owner seeing the template (visible_template)
    with reports.view (step 0) is can_open for the owner."""
    template = templates.visible_template(db, scope, schedule.template_id)
    _check_owner(db, scope, template, schedule.every, schedule.delivery)
    stored = _recipient_memberships(db, schedule)
    if not stored:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CHOOSE_SOMEONE)
    _check_share(scope, stored)
    schedule.status, schedule.paused_reason, schedule.consecutive_failures = "active", None, 0
    schedule.template_version = _fresh_version(db, template)
    schedule.next_run_at = next_run(schedule, scope.tenant, now)
    _audit(db, scope, "reports.schedule_resumed", schedule, {"template_id": schedule.template_id})
    db.commit()
    db.refresh(schedule)
    return schedule


def delete(db: Session, scope: OrgScope, schedule: ReportSchedule) -> None:
    _audit(db, scope, "reports.schedule_deleted", schedule, {"template_id": schedule.template_id})
    db.delete(schedule)  # its recipient and run rows go with it (ON DELETE CASCADE)
    db.commit()


def request_send_now(db: Session, scope: OrgScope, schedule: ReportSchedule, now: datetime) -> None:
    if schedule.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, RESUME_FIRST)
    if schedule.send_now_at is not None:
        return  # already waiting for the dispatcher
    since = now - timedelta(hours=1)
    manual = _count(db, select(ReportScheduleRun.id).where(
        ReportScheduleRun.schedule_id == schedule.id, ReportScheduleRun.manual.is_(True),
        ReportScheduleRun.created_at >= since))
    if manual >= SEND_NOW_PER_HOUR:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, SEND_NOW_BUSY)
    # Audit lines outlive a deleted schedule, so deleting and making it again doesn't reset this.
    asked = _count(db, select(AuditEvent.id).where(
        AuditEvent.action == SEND_REQUESTED, AuditEvent.actor_id == schedule.owner_user_id,
        AuditEvent.created_at >= since))
    if asked >= SEND_NOW_PER_OWNER_HOUR:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, SEND_NOW_OWNER_BUSY)
    schedule.send_now_at = now
    _audit(db, scope, SEND_REQUESTED, schedule, {"template_id": schedule.template_id})
    db.commit()


def _recipient_out(db: Session, membership: Membership, user: User, template: ReportTemplate, you: int | None,
                   show_email: bool) -> RecipientOut:
    is_you = you is not None and membership.id == you
    return RecipientOut(membership_id=membership.id, name=_name(user),
                        email=user.email if is_you or show_email else None, is_you=is_you,
                        can_open=can_open(db, membership, template))


def _by_name(people: list[RecipientOut]) -> list[RecipientOut]:
    return sorted(people, key=lambda p: (p.name.casefold(), p.membership_id))


def recipient_options(db: Session, scope: OrgScope, template: ReportTemplate) -> RecipientOptions:
    """Who the dialog offers: everyone who can sign in here for a holder of reports.share, otherwise only yourself."""
    members = _usable_members(db, scope.tenant_id)
    if not scope.can(Cap.REPORTS_SHARE):
        members = [(m, u) for m, u in members if m.id == scope.membership_id]
    show = scope.can(Cap.MEMBERS_VIEW)
    people = [_recipient_out(db, m, u, template, scope.membership_id, show) for m, u in members]
    return RecipientOptions(people=_by_name(people),
                            attachments_allowed=bool(scope.tenant and scope.tenant.report_attachment_domains))


def schedule_out(db: Session, schedule: ReportSchedule, scope: OrgScope | None = None) -> ScheduleOut:
    """The schedule as its owner sees it. Addresses other than the owner's show only for a scope with members.view."""
    template = db.get(ReportTemplate, schedule.template_id)
    tenant = db.get(Tenant, schedule.tenant_id)
    show = scope is not None and scope.can(Cap.MEMBERS_VIEW)
    rows = db.execute(select(Membership, User).join(User, Membership.user_id == User.id)
                      .join(ReportScheduleRecipient, ReportScheduleRecipient.membership_id == Membership.id)
                      .where(ReportScheduleRecipient.schedule_id == schedule.id)).all()
    last = db.scalar(select(ReportScheduleRun).where(ReportScheduleRun.schedule_id == schedule.id)
                     .order_by(ReportScheduleRun.created_at.desc(), ReportScheduleRun.id.desc()).limit(1))
    return ScheduleOut(
        id=schedule.id, template_id=schedule.template_id, template_name=template.name, every=schedule.every,
        at=schedule.at, weekday=schedule.weekday, monthday=schedule.monthday, time_zone=tenant.time_zone or "UTC",
        delivery=schedule.delivery, format=schedule.format,
        recipients=_by_name([_recipient_out(db, m, u, template, schedule.owner_membership_id, show) for m, u in rows]),
        status=schedule.status, paused_reason=schedule.paused_reason, next_run_at=schedule.next_run_at,
        last_run=None if last is None else RunOut(at=last.created_at, status=last.status, sent=last.sent,
                                                  skipped=last.skipped, failed=last.failed),
        send_now_pending=schedule.send_now_at is not None)
