"""Scheduled report emails: when one runs, which days each run covers, and who may schedule what, to whom.

The time logic is pure: times in and out are naive UTC, as the database stores them, and the zone comes from the
tenant passed in, so a change of the organisation's zone takes effect on the next call.

The rules: a schedule is only ever reached through its owner (_own_query), its template only through
visible_template, and its recipients are usable members of the template's organisation, held as membership ids, so
an address always comes from the user record. Audit lines hold ids and keys only.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import secrets
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request, status
from sqlalchemy import Select, func, or_, select, update
from sqlalchemy import delete as sql_delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, sessionmaker

from backend.database import SessionLocal, utcnow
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
    ReportEmailOut,
    RecipientOut,
    RunOut,
    ScheduleChange,
    ScheduleCreate,
    ScheduleOut,
)
from backend.schemas.reports import Period, ReportFilters
from backend.services import audit_service, email_service, local_time, roles
from backend.services.reports import epoch, exports, registry, render, templates, worker
from backend.services.reports.audit import scoped_audit_filters
from backend.services.reports.filters import resolve_period
from backend.services.reports.refusals import CallerGroupRefused, CustomRefused
from backend.services.reports.render import RenderSpec
from backend.services.reports.schedule_email import format_report_email, report_attachment
from backend.services.reports.worker import PoolStopped, RenderPool
from backend.services.scope import OrgScope, resolve_scope

log = logging.getLogger(__name__)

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


def _name(user: User, show_email: bool = False) -> str:
    """Full name; else the address for someone who may see addresses (members.view), else "A colleague"."""
    return user.full_name or (user.email if show_email else templates.NO_NAME)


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
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CANT_OPEN.format(name=_name(user, scope.can(Cap.MEMBERS_VIEW))))
    return [m for m, _ in people]


def _fresh_version(db: Session, template: ReportTemplate) -> int:
    """The template's version as the database holds it now, never a stale attribute (T6)."""
    return db.scalar(select(ReportTemplate.version).where(ReportTemplate.id == template.id))


def _audit(db: Session, scope: OrgScope, action: str, schedule: ReportSchedule, details: dict) -> None:
    audit_service.record_in(db, scope, action, target_type="report_schedule", target_id=schedule.id,
                            details=details)


def _write(db: Session, scope: OrgScope, schedule: ReportSchedule, template: ReportTemplate, body: ScheduleChange,
           people: list[Membership], action: str) -> ReportSchedule:
    for name in ("every", "at", "weekday", "monthday", "delivery", "format"):
        setattr(schedule, name, getattr(body, name))
    already = set(db.scalars(select(ReportScheduleRecipient.membership_id)
                             .where(ReportScheduleRecipient.schedule_id == schedule.id))) if schedule.id else set()
    re_added = _re_added(db, schedule.tenant_id, template.id, [m for m in people if m.id not in already])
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
        "recipients": [m.id for m in people], "re_added": re_added})
    db.commit()
    db.refresh(schedule)
    return schedule


def _re_added(db: Session, tenant_id: int, template_id: int, adding: list[Membership]) -> list[int]:
    """Of the memberships being added, those whose person once stopped this template's emails here. They are still
    added: the audit line is the record that they had asked to stop."""
    if not adding:
        return []
    stopped = {e.actor_id for e in db.scalars(select(AuditEvent).where(
        AuditEvent.tenant_id == tenant_id, AuditEvent.action == "reports.schedule_unsubscribed",
        AuditEvent.actor_id.in_([m.user_id for m in adding]))) if (e.details or {}).get("template_id") == template_id}
    return [m.id for m in adding if m.user_id in stopped]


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
    """Stop it until its owner resumes it. A waiting Send now is dropped with it, so a resume never sends at once.
    Doesn't commit: the caller commits it with whatever caused it."""
    if reason not in PAUSE_REASONS:
        raise ValueError(f"Unknown pause reason {reason!r}")
    schedule.status, schedule.paused_reason, schedule.next_run_at, schedule.send_now_at = "paused", reason, None, None
    audit_service.record(db, "reports.schedule_paused", tenant_id=schedule.tenant_id, actor=actor,
                         actor_role=actor_role, target_type="report_schedule", target_id=schedule.id,
                         details={"template_id": schedule.template_id, "reason": reason})


def template_edited(db: Session, template: ReportTemplate, editor: User) -> int:
    """Call right after the version bump, before the commit. The editor's own schedules take the new version; anyone
    else's active schedule on the template pauses, as `template_changed` (T6). Returns how many paused."""
    version = _fresh_version(db, template)
    paused = 0
    for schedule in db.scalars(select(ReportSchedule).where(ReportSchedule.template_id == template.id,
                                                            ReportSchedule.status == "active")):
        if schedule.owner_user_id == editor.id:
            schedule.template_version = version
            continue
        owner = db.get(User, schedule.owner_user_id)
        pause(db, schedule, "template_changed", actor=owner, actor_role="schedule")
        paused += 1
    return paused


def replan_tenant(db: Session, tenant: Tenant, now: datetime) -> int:
    """The organisation's zone changed: every active schedule's next run is worked out again in the new zone."""
    count = 0
    for schedule in db.scalars(select(ReportSchedule).where(ReportSchedule.tenant_id == tenant.id,
                                                            ReportSchedule.status == "active")):
        schedule.next_run_at = next_run(schedule, tenant, now)
        count += 1
    return count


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


def my_report_emails(db: Session, user: User) -> list[ReportEmailOut]:
    """The schedules, in any organisation, that email this person: only their own recipient rows, and of each schedule
    only the template's name, the owner's name, the organisation and when it goes. Never the other recipients."""
    owner = aliased(User)
    rows = db.execute(
        select(ReportScheduleRecipient.id, Tenant.name, ReportTemplate.name, ReportSchedule, owner)
        .join(Membership, Membership.id == ReportScheduleRecipient.membership_id)
        .join(ReportSchedule, ReportSchedule.id == ReportScheduleRecipient.schedule_id)
        .join(ReportTemplate, ReportTemplate.id == ReportSchedule.template_id)
        .join(Tenant, Tenant.id == ReportSchedule.tenant_id)
        .join(owner, owner.id == ReportSchedule.owner_user_id)
        .where(Membership.user_id == user.id)
        .order_by(Tenant.name, ReportTemplate.name, ReportScheduleRecipient.id)).all()
    return [ReportEmailOut(id=rid, organisation=org, template_name=template, every=s.every, at=s.at, weekday=s.weekday,
                           monthday=s.monthday, owner_name=_name(o)) for rid, org, template, s, o in rows]


def unsubscribe(db: Session, user: User, recipient_id: int, request: Request | None) -> None:
    """Stop one scheduled report emailing this person. The row is found by its id and the signed-in user together,
    so anyone else's row is a 404 (S3). The audit line holds ids only."""
    found = db.execute(
        select(ReportScheduleRecipient, ReportSchedule, Membership)
        .join(Membership, Membership.id == ReportScheduleRecipient.membership_id)
        .join(ReportSchedule, ReportSchedule.id == ReportScheduleRecipient.schedule_id)
        .where(ReportScheduleRecipient.id == recipient_id, Membership.user_id == user.id)).first()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    recipient, schedule, membership = found
    audit_service.record(db, "reports.schedule_unsubscribed", tenant_id=schedule.tenant_id, actor=user,
                         actor_role=roles.spec_of(db, membership).label, request=request,
                         target_type="report_schedule", target_id=schedule.id,
                         details={"schedule_id": schedule.id, "template_id": schedule.template_id})
    db.delete(recipient)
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
    return RecipientOut(membership_id=membership.id, name=_name(user, is_you or show_email),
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
                            attachments_allowed=bool(scope.tenant and scope.tenant.report_attachment_domains),
                            organisation=scope.tenant.name, time_zone=scope.tenant.time_zone or "UTC")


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
        last_run=None if last is None else RunOut(at=last.created_at, status=last.status, reason=last.reason,
                                                  sent=last.sent, skipped=last.skipped, failed=last.failed),
        send_now_pending=schedule.send_now_at is not None)


# --- claiming due schedules and checking the owner (Task 7)
PAUSE_AFTER_FAILURES = 3
CLAIMS_PER_TICK = 200
INTERRUPTED_AFTER = timedelta(hours=1)
SENDING, SENT, SKIPPED, FAILED = "sending", "sent", "skipped", "failed"


@dataclass(frozen=True)
class Claim:
    schedule_id: int
    intended_at: datetime
    manual: bool
    # The run row claim_due committed with the claim (T3); None when prepare_run is to make it
    run_id: int | None = field(default=None, compare=False)


@dataclass(frozen=True)
class RunPlan:
    """One run, in plain values. The period is pinned from the time the run was meant for: the sender asks for these
    days as custom dates, so a catch-up run covers the days it was due for, never the days around now."""
    run_id: int
    schedule_id: int
    tenant_id: int
    template_id: int
    report_key: str
    owner_user_id: int
    owner_name: str
    organisation: str
    template_name: str
    period_first: date
    period_last: date
    period_label: str
    intended_at: datetime
    delivery: str
    fmt: str
    manual: bool
    epoch: int
    recipients: tuple[int, ...]  # membership ids


def claim(db: Session, schedule_id: int, old: datetime, new: datetime | None, *, manual: bool,
          commit: bool = True) -> bool:
    """Compare and set: the schedule moves on only while it still holds `old`, so two ticks never take the same
    period. With commit=False the claim stays in the open transaction, for the caller to commit with its run row."""
    if manual:
        query = (update(ReportSchedule).where(ReportSchedule.id == schedule_id, ReportSchedule.send_now_at == old)
                 .values(send_now_at=None))
    else:
        query = (update(ReportSchedule).where(ReportSchedule.id == schedule_id, ReportSchedule.status == "active",
                                              ReportSchedule.next_run_at == old)
                 .values(next_run_at=new))
    won = db.execute(query.execution_options(synchronize_session=False)).rowcount == 1
    if commit:
        db.commit()
    return won


def _fresh(db: Session, model, key):
    """The row as the database holds it now: the app's sessions keep objects across commits (expire_on_commit off)."""
    return None if key is None else db.get(model, key, populate_existing=True)


def _period(template: ReportTemplate | None, tenant: Tenant, intended: datetime) -> Period | None:
    """The days the run covers, or None while the template can't be read (it pauses at its own step)."""
    if template is None:
        return None
    try:
        return period_for(templates.load_filters(template), tenant, intended)
    except templates.TemplateRefused:
        return None


def _new_run(schedule: ReportSchedule, claimed: Claim, period: Period, status_: str,
             reason: str | None = None) -> ReportScheduleRun:
    """A run row with the days it covers. Never with guessed days: a row on any other day could take the place of a
    later period in the unique index."""
    return ReportScheduleRun(tenant_id=schedule.tenant_id, schedule_id=schedule.id, period_first_day=period.first_day,
                             period_last_day=period.last_day, intended_at=claimed.intended_at, manual=claimed.manual,
                             status=status_, reason=reason, finished_at=None if status_ == SENDING else utcnow())


def _claim_one(db: Session, schedule: ReportSchedule, tenant: Tenant, template: ReportTemplate | None,
               candidate: Claim, old: datetime, new: datetime | None) -> Claim | None:
    """The claim and its `sending` row in one commit (T3). A template that can't be read pauses in that same commit,
    so a claim is never left with neither a row nor a pause. A period that already has its row is still claimed past,
    alone, so it isn't due again every tick."""
    if not claim(db, schedule.id, old, new, manual=candidate.manual, commit=False):
        db.rollback()
        return None
    period = _period(template, tenant, candidate.intended_at)
    if period is None:  # unreadable: there are no days to give a row
        pause(db, schedule, "unreadable", actor=db.get(User, schedule.owner_user_id), actor_role="schedule")
        db.commit()
        return None
    row = _new_run(schedule, candidate, period, SENDING)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        claim(db, schedule.id, old, new, manual=candidate.manual)
        return None
    return Claim(candidate.schedule_id, candidate.intended_at, candidate.manual, run_id=row.id)


def claim_due(db: Session, now: datetime) -> list[Claim]:
    """Active schedules due now (a missed run sends only the latest period) and Send now requests, each claimed with
    its run row, at most CLAIMS_PER_TICK schedules a tick. A schedule with both gives two claims: the scheduled run
    and the manual one."""
    due = list(db.scalars(
        select(ReportSchedule).where(ReportSchedule.status == "active",
                                     or_(ReportSchedule.next_run_at <= now, ReportSchedule.send_now_at.is_not(None)))
        .order_by(ReportSchedule.next_run_at, ReportSchedule.id).limit(CLAIMS_PER_TICK)
        .execution_options(populate_existing=True)))
    claims: list[Claim] = []
    for schedule in due:
        old_next, old_asked = schedule.next_run_at, schedule.send_now_at
        tenant = db.get(Tenant, schedule.tenant_id)
        template = db.get(ReportTemplate, schedule.template_id)
        wanted = []
        if old_next is not None and old_next <= now:
            wanted.append((Claim(schedule.id, latest_due(schedule, tenant, now), False), old_next,
                           next_run(schedule, tenant, now)))
        if old_asked is not None:
            wanted.append((Claim(schedule.id, now, True), old_asked, None))
        for candidate, old, new in wanted:
            won = _claim_one(db, schedule, tenant, template, candidate, old, new)
            if won is not None:
                claims.append(won)
    return claims


def _owner_problem(db: Session, schedule: ReportSchedule, owner: User,
                   recipients: list[int]) -> tuple[str | None, OrgScope | None]:
    """The owner-side checks, in the global order: the account, an operator still an operator, resolve_scope for
    that same membership, then the caps. Returns (pause reason, scope)."""
    if not owner.is_active:
        return "owner_access", None
    if schedule.owner_membership_id is None and not owner.is_super_admin:
        return "owner_access", None
    try:
        scope = resolve_scope(db, owner, schedule.tenant_id)
    except HTTPException:
        return "owner_access", None
    if scope.membership_id != schedule.owner_membership_id:
        return "owner_access", None
    if not (scope.can(Cap.REPORTS_VIEW) and scope.can(Cap.REPORTS_SCHEDULE)):
        return "owner_access", None
    if schedule.delivery == "attachment" and not scope.can(Cap.REPORTS_EXPORT):
        return "owner_access", None
    if any(r != schedule.owner_membership_id for r in recipients) and not scope.can(Cap.REPORTS_SHARE):
        return "owner_access", None
    return None, scope


def _template_problem(db: Session, schedule: ReportSchedule, scope: OrgScope) -> str | None:
    try:
        template = templates.visible_template(db, scope, schedule.template_id)
    except HTTPException:
        return "template_hidden"
    if not templates.may_run(scope, template):  # the owner still sees it, but can't run it any more
        return "owner_access"
    if _fresh_version(db, template) != schedule.template_version:
        return "template_changed"
    try:
        filters = templates.load_filters(template)  # before any range check (T5)
        if range_problem(filters, schedule.every):
            return "range"
        request = templates.template_request(db, scope, template, 1, template.sort, template.desc)
        report = registry.report_def(template.report_key)
        if report is not None:  # as a run would check it, in the owner's access: one that can't run pauses once
            registry.check(report, request.filters, scope, definition=request.definition)
    except CustomRefused:  # the owner can't run their own custom report as defined (calls.view, say)
        return "owner_access"
    except registry.Refused as refused:
        return "owner_access" if refused.status == 404 else "unreadable"
    except templates.MissingDepartment:
        return "missing_department"
    except templates.OutsideDepartments:
        return "owner_access"
    except templates.TemplateRefused:  # Unreadable, and any later kind of it
        return "unreadable"
    return None


def _record_run(db: Session, schedule: ReportSchedule, tenant: Tenant, claimed: Claim, period: Period | None,
                status_: str, reason: str | None = None) -> ReportScheduleRun | None:
    """The claim's own row, now with its outcome, or a new row. None when the claim's row is gone or already done."""
    if claimed.run_id is not None:
        row = _fresh(db, ReportScheduleRun, claimed.run_id)
        if row is None or row.status != SENDING:
            return None
        row.status, row.reason = status_, reason
        row.finished_at = None if status_ == SENDING else utcnow()
        if status_ == SENDING:
            # The run starts now. fail_interrupted ages a run from created_at, and every claim in a tick is made at
            # the start of the tick, so a long tick's later runs would otherwise look interrupted.
            row.created_at = utcnow()
        return row
    row = _new_run(schedule, claimed, period, status_, reason)
    db.add(row)
    return row


def _commit_run(db: Session) -> bool:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # the unique index: that period was already sent
        return False
    return True


def prepare_run(db: Session, claimed: Claim) -> RunPlan | None:
    """Every check, at every run, against the database as it is now. None when nothing is to be sent: the schedule is
    gone or was paused since the claim, the organisation is off (a skipped run), the owner or template no longer
    allows it (a pause), or this period already has its run."""
    schedule = _fresh(db, ReportSchedule, claimed.schedule_id)
    if schedule is None:
        return None
    tenant = _fresh(db, Tenant, schedule.tenant_id)
    template = _fresh(db, ReportTemplate, schedule.template_id)
    owner = _fresh(db, User, schedule.owner_user_id)
    period = _period(template, tenant, claimed.intended_at)  # first, so every run row below has its days

    if schedule.status != "active":  # paused between the claim and now: its reason stands, with no second line
        if claimed.run_id is not None:
            _record_run(db, schedule, tenant, claimed, period, SKIPPED, schedule.paused_reason)
            db.commit()
        return None

    if not tenant.is_active:  # before everything else, an operator's schedule included; not a pause
        # Unreadable gives no days, so no new row: a guessed day could block a later period's row. The claim's own row
        # already has its days, so it is closed whatever the template is now.
        if (period is not None or claimed.run_id is not None) and _record_run(db, schedule, tenant, claimed, period, SKIPPED,
                                              "organisation_off") is None:
            db.rollback()
            return None
        audit_service.record(db, "reports.schedule_skipped", tenant_id=schedule.tenant_id, actor=owner,
                             actor_role="schedule", target_type="report_schedule", target_id=schedule.id,
                             details={"template_id": schedule.template_id, "reason": "organisation_off"})
        _commit_run(db)
        return None

    recipients = list(db.scalars(select(ReportScheduleRecipient.membership_id)
                                 .where(ReportScheduleRecipient.schedule_id == schedule.id)
                                 .order_by(ReportScheduleRecipient.membership_id)))
    reason, scope = _owner_problem(db, schedule, owner, recipients)
    if reason is None:
        reason = _template_problem(db, schedule, scope)
    if reason is None and not recipients:
        reason = "no_recipients"
    if reason is not None:
        if claimed.run_id is not None:  # the claim's row says why nothing went
            _record_run(db, schedule, tenant, claimed, period, SKIPPED, reason)
        pause(db, schedule, reason, actor=owner, actor_role="schedule")
        db.commit()
        return None

    row = _record_run(db, schedule, tenant, claimed, period, SENDING)
    if row is None:
        db.rollback()
        return None
    if not _commit_run(db):
        return None
    return RunPlan(
        run_id=row.id, schedule_id=schedule.id, tenant_id=schedule.tenant_id, template_id=template.id,
        report_key=template.report_key, owner_user_id=owner.id, owner_name=_name(owner), organisation=tenant.name,
        template_name=template.name, period_first=period.first_day, period_last=period.last_day,
        period_label=period.label, intended_at=claimed.intended_at, delivery=schedule.delivery, fmt=schedule.format,
        manual=claimed.manual, epoch=epoch.current(db, schedule.tenant_id), recipients=tuple(recipients))


def _count_run(db: Session, schedule: ReportSchedule, failed: bool, now: datetime) -> None:
    schedule.last_run_at = now
    if not failed:
        return
    schedule.consecutive_failures = (schedule.consecutive_failures or 0) + 1
    if schedule.consecutive_failures >= PAUSE_AFTER_FAILURES and schedule.status == "active":
        pause(db, schedule, "failures", actor=db.get(User, schedule.owner_user_id), actor_role="schedule")


def finish_run(db: Session, run_id: int, *, sent: int, skipped: int, failed: int, reason: str | None = None,
               paused: str | None = None) -> None:
    """The run's outcome, once. A run row gone meanwhile (template deleted, organisation erased) or already finished
    ends quietly (T14). A run its schedule's pause ended part-way keeps the pause code as its reason: sent when
    anything went, otherwise skipped, and never a failure."""
    if paused is not None:
        outcome, reason = (SENT if sent > 0 else SKIPPED), paused
    else:
        outcome = FAILED if reason is not None or (failed > 0 and sent == 0) else SENT if sent > 0 else SKIPPED
    now = utcnow()
    marked = db.execute(update(ReportScheduleRun)
                        .where(ReportScheduleRun.id == run_id, ReportScheduleRun.status == SENDING)
                        .values(status=outcome, reason=reason, sent=sent, skipped=skipped, failed=failed,
                                finished_at=now)
                        .execution_options(synchronize_session=False))
    if marked.rowcount != 1:
        db.rollback()
        return
    schedule_id = db.scalar(select(ReportScheduleRun.schedule_id).where(ReportScheduleRun.id == run_id))
    schedule = _fresh(db, ReportSchedule, schedule_id)
    if schedule is not None:
        if outcome == SENT:
            schedule.consecutive_failures = 0
        _count_run(db, schedule, outcome == FAILED, now)
    db.commit()


def fail_interrupted(db: Session, now: datetime) -> int:
    """Runs still sending an hour after they began were cut off by a restart: failed, counted as failures, audited
    (T3). Files a cut-off run left go with Project 2's hourly orphan sweep: no folder is made or swept here (T18)."""
    stale = list(db.scalars(select(ReportScheduleRun.id).where(ReportScheduleRun.status == SENDING,
                                                               ReportScheduleRun.created_at < now - INTERRUPTED_AFTER)
                            .order_by(ReportScheduleRun.id)))
    failed = 0
    for run_id in stale:
        marked = db.execute(update(ReportScheduleRun)
                            .where(ReportScheduleRun.id == run_id, ReportScheduleRun.status == SENDING)
                            .values(status=FAILED, reason="interrupted", finished_at=now)
                            .execution_options(synchronize_session=False))
        if marked.rowcount != 1:
            db.rollback()
            continue
        schedule = _fresh(db, ReportSchedule,
                          db.scalar(select(ReportScheduleRun.schedule_id).where(ReportScheduleRun.id == run_id)))
        if schedule is None:  # never with foreign keys on; the run is still failed
            db.commit()
            failed += 1
            continue
        audit_service.record(db, "reports.schedule_failed", tenant_id=schedule.tenant_id,
                             actor=db.get(User, schedule.owner_user_id), actor_role="schedule",
                             target_type="report_schedule", target_id=schedule.id,
                             details={"template_id": schedule.template_id, "reason": "interrupted"})
        _count_run(db, schedule, True, now)
        db.commit()
        failed += 1
    return failed


# --- sending: each recipient's own copy, through the render pool, by TLS mail only (Task 8)
DISPATCH_EVERY = timedelta(seconds=30)
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
SKIP_REASONS: tuple[str, ...] = ("inactive", "no_access", "no_reports_view", "template_not_shared",
                                 "erased_during_build", "send_failed", "no_calls_view", "preparing")
# Every database call and every send of the dispatcher: its own two threads, never the default pool, so a slow mail
# server holds no thread of the web server and never delays the downloads' ready email (T9)
_MAIL_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report-mail")


@dataclass(frozen=True)
class Recipient:
    membership_id: int
    user_id: int
    email: str
    mode: Literal["link", "attachment"]
    fmt: str
    downgraded: str | None
    spec: RenderSpec
    # The filters as the sent line keeps them (scoped_audit_filters, T11): never typed caller data
    filters: dict = field(default_factory=dict, compare=False)
    seen: dict = field(default_factory=dict, compare=False)  # registry.view_details: a Caller history's caller_ref


def _domain(email: str) -> str | None:
    return email.rsplit("@", 1)[1].lower() if "@" in email else None


UNRUNNABLE = "paused:unreadable"  # recipient_for: the template can't run for anyone, so the schedule pauses


def _custom_skip(refused: CustomRefused) -> str:
    """A recipient a custom report refuses: grouping by caller needs View call logs (no_calls_view, as Top callers);
    no column open to them is no_access."""
    return "no_calls_view" if isinstance(refused, CallerGroupRefused) else "no_access"


def recipient_for(db: Session, plan: RunPlan, membership_id: int) -> Recipient | str:
    """The recipient's copy, as their own access allows it now (S1), or why they get nothing; UNRUNNABLE when the
    template itself can't run, so the schedule pauses. The address is the user record's; the epoch is read here, for
    each recipient (T15)."""
    tenant = _fresh(db, Tenant, plan.tenant_id)
    membership = _fresh(db, Membership, membership_id)
    if (tenant is None or not tenant.is_active or membership is None or not membership.is_active
            or membership.accepted_at is None or membership.tenant_id != plan.tenant_id):
        return "inactive"
    user = _fresh(db, User, membership.user_id)
    if user is None or not user.is_active:
        return "inactive"
    try:
        rscope = resolve_scope(db, user, plan.tenant_id)
    except HTTPException:
        return "no_access"
    if rscope.membership_id != membership_id:
        return "no_access"
    if not rscope.can(Cap.REPORTS_VIEW):
        return "no_reports_view"
    report = registry.report_def(plan.report_key)
    if report is not None and not registry.runnable(report, rscope):  # first: the template is hidden from them too
        return "no_calls_view"
    template = _fresh(db, ReportTemplate, plan.template_id)
    refused = templates.custom_refusal(rscope, template) if template is not None else None  # hidden from them too
    if refused is not None:
        return _custom_skip(refused)
    try:
        template = templates.visible_template(db, rscope, plan.template_id)
    except HTTPException:
        return "template_not_shared"
    try:
        request = templates.template_request(db, rscope, template, 1, template.sort, template.desc)
    except templates.TemplateRefused:  # OutsideDepartments and the rest: never a wider copy
        return "no_access"
    if report is not None:  # an unknown report is Unreadable, refused above
        try:
            request = request.model_copy(update={"filters": registry.check(report, request.filters, rscope,
                                                                           definition=request.definition)})
        except CustomRefused as refused:  # this recipient can't run the custom report: skipped, the run goes on
            return _custom_skip(refused)
        except registry.Refused as refused:  # only "they can't run this report" is no_calls_view
            return "no_calls_view" if refused.status == 404 else UNRUNNABLE
        # never a copy that undercounts while numbers are filled in
        if registry.waits(db, report, request.filters, request.definition):
            return "preparing"
    # The days the run was meant for, pinned: a catch-up run never covers the days around now
    request = request.model_copy(update={"filters": request.filters.model_copy(update={
        "range": "custom", "date_from": plan.period_first, "date_to": plan.period_last})})
    attachment, downgraded = plan.delivery == "attachment", None
    if attachment and not rscope.can(Cap.REPORTS_EXPORT):
        attachment, downgraded = False, "no_export"
    elif attachment and _domain(user.email) not in {d.lower() for d in tenant.report_attachment_domains or []}:
        attachment, downgraded = False, "domain"
    fmt = plan.fmt if attachment else "csv"  # a link's file only counts the rows, and is deleted unsent
    spec = RenderSpec(tenant_id=plan.tenant_id, user_id=user.id, membership_id=membership_id,
                      report_key=plan.report_key, template_id=plan.template_id, request_json=request.model_dump_json(),
                      fmt=fmt, row_cap=render.row_cap_for(fmt), epoch=epoch.current(db, plan.tenant_id),
                      mask_forced=attachment, fingerprint=exports.scope_fingerprint(rscope), needs_export=attachment)
    ctx = render.report_context(db, rscope, for_export=True)
    return Recipient(membership_id=membership_id, user_id=user.id, email=user.email,
                     mode="attachment" if attachment else "link", fmt=fmt, downgraded=downgraded, spec=spec,
                     filters=scoped_audit_filters(request.filters, rscope, ctx),
                     seen=registry.view_details(report, request.filters, rscope) if report is not None else {})


def _period_out(plan: RunPlan) -> dict:
    return {"from": plan.period_first.isoformat(), "to": plan.period_last.isoformat()}


def _audit_run(db: Session, plan: RunPlan, action: str, details: dict) -> None:
    """In the owner's name, as the schedule: never a recipient's account. Ids and counts only."""
    audit_service.record(db, action, tenant_id=plan.tenant_id, actor=db.get(User, plan.owner_user_id),
                         actor_role="schedule", target_type="report_schedule", target_id=plan.schedule_id,
                         details={"schedule_id": plan.schedule_id, "template_id": plan.template_id, **details})


def _skip(db: Session, plan: RunPlan, membership_id: int, reason: str) -> None:
    _audit_run(db, plan, "reports.schedule_skipped",
               {"period": _period_out(plan), "recipient": membership_id, "reason": reason})
    db.commit()


def _run_live(db: Session, plan: RunPlan) -> bool:
    """The run's row is still sending and its schedule still active: a run whose row went (template deleted,
    organisation erased) or whose schedule was paused sends nothing more (T14)."""
    row_status = db.scalar(select(ReportScheduleRun.status).where(ReportScheduleRun.id == plan.run_id))
    schedule_status = db.scalar(select(ReportSchedule.status).where(ReportSchedule.id == plan.schedule_id))
    return row_status == SENDING and schedule_status == "active"


def _next_recipient(db: Session, plan: RunPlan, membership_id: int) -> Recipient | str | None:
    """The recipient's copy, or a recorded skip reason; None when the run is to send nothing more."""
    if not _run_live(db, plan):
        return None
    found = recipient_for(db, plan, membership_id)
    if found == UNRUNNABLE:
        _pause_now(db, plan, "unreadable")
    elif isinstance(found, str):
        _skip(db, plan, membership_id, found)
    return found


def _smtp_for(db: Session, plan: RunPlan):
    return email_service.resolve_smtp_config(db, db.get(Tenant, plan.tenant_id))


def _fail_run(db: Session, plan: RunPlan, reason: str) -> None:
    _audit_run(db, plan, "reports.schedule_failed", {"reason": reason})
    finish_run(db, plan.run_id, sent=0, skipped=0, failed=0, reason=reason)  # commits the line with the run


def _finish(db: Session, run_id: int, sent: int, skipped: int, failed: int, paused: str | None) -> None:
    finish_run(db, run_id, sent=sent, skipped=skipped, failed=failed, paused=paused)


def _pause_now(db: Session, plan: RunPlan, reason: str) -> None:
    schedule = _fresh(db, ReportSchedule, plan.schedule_id)
    if schedule is not None and schedule.status == "active":
        pause(db, schedule, reason, actor=db.get(User, plan.owner_user_id), actor_role="schedule")
        db.commit()


def _deliver(db: Session, plan: RunPlan, rec: Recipient, config, message: tuple[str, str, str],
             attachments: list | None, expected_epoch: int | None, rows: int, mode: str,
             downgraded: str | None) -> tuple[str, int | None]:
    """One send. An attachment goes only while no erase happened since its build began: the epoch is read here, just
    before the send. Returns ("sent" | "failed" | "gone" | "erased", the new epoch when erased)."""
    if not _run_live(db, plan):
        return "gone", None
    if expected_epoch is not None:
        now_epoch = epoch.current(db, plan.tenant_id)
        if now_epoch != expected_epoch:
            return "erased", now_epoch
    subject, text, html_body = message
    sent, _ = email_service.send_email_sync(config, rec.email, subject, text, html_body, attachments=attachments)
    if not sent:  # the server's words stay out of the log: they can name the address
        _skip(db, plan, rec.membership_id, "send_failed")
        return "failed", None
    # Ids only: the recipient is their membership, never their address
    details = {"report": plan.report_key, "period": _period_out(plan), "recipient": rec.membership_id,
               "delivery": mode, "rows": rows, "downgraded": downgraded, "manual": plan.manual,
               "filters": rec.filters, **rec.seen}
    if mode == "attachment":
        details["format"] = rec.spec.fmt
    _record_sent(db, plan, rec, details)
    return "sent", None


def _record_sent(db: Session, plan: RunPlan, rec: Recipient, details: dict) -> None:
    """The sent line for a copy that went: tried twice, and never raises, so a copy that went is never taken for
    one that failed. A line that can't be written at all is logged."""
    for attempt in range(2):
        try:
            _audit_run(db, plan, "reports.schedule_sent", details)
            db.commit()
            return
        except Exception:
            db.rollback()
            if attempt:
                log.exception("A scheduled report went out but its audit line couldn't be written "
                              "(schedule %s, recipient %s)", plan.schedule_id, rec.membership_id)


def _unlink(path: Path) -> None:
    exports.unlink_files([path, path.with_name(path.name + ".part")])


def _refused_reason(refused: templates.TemplateRefused) -> str | None:
    """A refusal the build met (T4): the pause it makes, or None for one that is this recipient's own."""
    if isinstance(refused, templates.OutsideDepartments):
        return None
    if isinstance(refused, templates.MissingDepartment):
        return "missing_department"
    return "unreadable"


async def _send_one(plan: RunPlan, rec: Recipient, config, off, pool: RenderPool) -> str:
    """Build and send one recipient's copy: "sent", "skipped", "failed", "paused:<code>" when a pause ends the run, or
    "stop" when the run is to send nothing more. Its file is deleted on every path."""
    spec = rec.spec
    try:
        out = exports.exports_dir(plan.tenant_id) / f"schedule-{secrets.token_urlsafe(16)}.{spec.fmt}"
    except (exports.ExportStorageError, OSError):
        log.exception("The downloads folder can't be used for scheduled report %s", plan.schedule_id)
        await off(_skip, plan, rec.membership_id, "send_failed")
        return "failed"
    try:
        for _ in range(2):  # built once more after an erase; a second erase skips them
            try:
                outcome = await pool.run(spec, out)
            except render.AccessChanged:
                if rec.user_id == plan.owner_user_id:
                    await off(_pause_now, plan, "owner_access")
                    return "paused:owner_access"
                await off(_skip, plan, rec.membership_id, "no_access")
                return "skipped"
            except templates.TemplateRefused as refused:
                reason = _refused_reason(refused)
                if reason is None:
                    await off(_skip, plan, rec.membership_id, "no_access")
                    return "skipped"
                await off(_pause_now, plan, reason)
                return f"paused:{reason}"
            except PoolStopped:
                raise  # shutting down: the run stays sending, for fail_interrupted
            except (worker.RenderTimeout, worker.RenderCrashed) as err:
                log.warning("A scheduled report copy couldn't be built (schedule %s): %s", plan.schedule_id,
                            type(err).__name__)
                await off(_skip, plan, rec.membership_id, "send_failed")
                return "failed"
            except Exception:
                log.exception("A scheduled report copy couldn't be built (schedule %s)", plan.schedule_id)
                await off(_skip, plan, rec.membership_id, "send_failed")
                return "failed"
            mode, downgraded = rec.mode, rec.downgraded
            if mode == "attachment" and out.stat().st_size > ATTACHMENT_MAX_BYTES:
                mode, downgraded = "link", "too_large"
            attached = mode == "attachment"
            message = format_report_email(
                organisation=plan.organisation, template_name=plan.template_name, template_id=plan.template_id,
                tenant_id=plan.tenant_id, period_label=plan.period_label, first=plan.period_first,
                last=plan.period_last, rows=outcome.rows, truncated=outcome.truncated, owner_name=plan.owner_name,
                attachment_format=spec.fmt if attached else None)
            attachments = [report_attachment(spec.fmt, out, plan.report_key, plan.intended_at)] if attached else None
            result, new_epoch = await off(_deliver, plan, rec, config, message, attachments,
                                          spec.epoch if attached else None, outcome.rows, mode, downgraded)
            if result != "erased":
                return {"sent": "sent", "failed": "failed"}.get(result, "stop")
            _unlink(out)  # what it holds may be what was erased
            spec = dataclasses.replace(spec, epoch=new_epoch)
        await off(_skip, plan, rec.membership_id, "erased_during_build")
        return "skipped"
    finally:
        _unlink(out)


async def _send_run(plan: RunPlan, off, pool: RenderPool) -> None:
    config = await off(_smtp_for, plan)
    if config is None or not email_service.is_encrypted(config):  # S8, D2: no scheduled report without TLS
        await off(_fail_run, plan, "no_server" if config is None else "no_tls")
        return
    sent = skipped = failed = 0
    paused = None
    for membership_id in plan.recipients:
        await asyncio.sleep(0)  # between recipients, a waiting download gets the pool (T10)
        outcome = await _recipient_round(plan, membership_id, config, off, pool)
        if outcome == "stop":
            break
        if outcome.startswith("paused:"):
            paused = outcome.removeprefix("paused:")
            break
        sent += outcome == "sent"
        skipped += outcome == "skipped"
        failed += outcome == "failed"
    try:
        await off(_finish, plan.run_id, sent, skipped, failed, paused)
    except Exception:  # the row stays sending, and fail_interrupted takes it within the hour
        log.exception("A scheduled report run couldn't be finished (schedule %s, run %s)", plan.schedule_id,
                      plan.run_id)


async def _recipient_round(plan: RunPlan, membership_id: int, config, off, pool: RenderPool) -> str:
    """One recipient, start to finish. Any error (a locked database, say) fails that recipient only: logged, recorded
    as send_failed as far as it can be, and the run goes on to the next. A copy that went is never counted here: its
    send never raises (_deliver)."""
    try:
        found = await off(_next_recipient, plan, membership_id)
        if found is None:
            return "stop"
        if isinstance(found, str):
            return found if found == UNRUNNABLE else "skipped"
        return await _send_one(plan, found, config, off, pool)
    except PoolStopped:
        raise
    except Exception:
        log.exception("A scheduled report copy couldn't be sent (schedule %s, recipient %s)", plan.schedule_id,
                      membership_id)
        try:
            await off(_skip, plan, membership_id, "send_failed")
        except Exception:
            log.exception("Couldn't record the failed copy (schedule %s, recipient %s)", plan.schedule_id,
                          membership_id)
        return "failed"


def _with_session(session_factory: sessionmaker, fn: Callable, *args):
    with session_factory() as db:
        return fn(db, *args)


async def dispatch_due(now: datetime, *, session_factory: sessionmaker = SessionLocal,
                       pool: RenderPool | None = None) -> int:
    """One tick: runs cut off by a restart fail, then every due schedule is claimed and sent. Returns the runs
    handled. Builds go through the render pool only; while it isn't running nothing is claimed."""
    pool = pool if pool is not None else worker.render_pool
    if not pool.started:
        return 0
    loop = asyncio.get_running_loop()

    async def off(fn: Callable, *args):
        return await loop.run_in_executor(_MAIL_POOL, partial(_with_session, session_factory, fn, *args))

    await off(fail_interrupted, now)  # only here, at the start of the one loop's tick
    handled = 0
    for claimed in await off(claim_due, now):
        try:
            plan = await off(prepare_run, claimed)
            if plan is None:
                continue
            handled += 1
            await _send_run(plan, off, pool)
        except PoolStopped:
            return handled  # the runs left sending are failed as interrupted later
        except Exception:
            log.exception("A scheduled report run failed (schedule %s)", claimed.schedule_id)
    return handled


async def work(session_factory: sessionmaker, pool: RenderPool) -> None:
    """For ever, in the one process that holds the scheduler lock: a tick, then a rest. A failed tick is logged and
    never ends the loop. A task of its own, so the shutdown ends it before the render pool (T4)."""
    while True:
        try:
            await dispatch_due(utcnow(), session_factory=session_factory, pool=pool)
        except Exception:
            log.exception("A scheduled report round failed")
        await asyncio.sleep(DISPATCH_EVERY.total_seconds())
