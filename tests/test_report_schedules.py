"""Scheduled report emails (Project 3): the tables (one run per period, nothing outlives what it hangs on), and the
rules for who may schedule which template, to whom."""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from backend.database import run_migrations, utcnow
from backend.models import (
    AuditEvent,
    MemberRole,
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
)
from backend.schemas.report_schedules import ScheduleChange, ScheduleCreate
from backend.services import memberships
from backend.services.reports import templates
from backend.services.reports.schedules import (
    PAUSE_REASONS,
    can_open,
    change,
    create,
    delete,
    list_own,
    next_run,
    own_schedule,
    pause,
    recipient_options,
    request_send_now,
    resume,
    schedule_out,
    unsubscribe,
)
from backend.services.scope import resolve_scope
from tests.conftest import make_member
from tests.report_helpers import audit_lines, scope_for
from tests.schedule_helpers import last_audit, make_schedule, make_template, mid, scope_of
from tests.test_reports_router import CSRF


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def _run(schedule, **fields) -> ReportScheduleRun:
    return ReportScheduleRun(tenant_id=schedule.tenant_id, schedule_id=schedule.id, period_first_day=date(2026, 11, 23),
                             period_last_day=date(2026, 11, 23), intended_at=datetime(2026, 11, 24, 4), status="sent",
                             **fields)


def test_upgrading_adds_report_attachment_domains(engine, tenant):   # one organisation row already there
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN report_attachment_domains"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert "report_attachment_domains" in {r[1] for r in conn.execute(text("PRAGMA table_info(tenants)"))}
        assert conn.execute(text("SELECT report_attachment_domains FROM tenants")).scalars().all() == ["[]"]


def test_scheduled_period_unique_manual_runs_not(db, tenant, owner):
    schedule = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
    db.add(_run(schedule)); db.commit()
    db.add_all([_run(schedule, manual=True), _run(schedule, manual=True)]); db.commit()
    db.add(_run(schedule))
    with pytest.raises(IntegrityError):
        db.commit()


def test_removed_member_schedules_and_recipient_rows_deleted(db, tenant, owner, manager):
    schedule = make_schedule(db, make_template(db, tenant, manager), manager, [manager, owner])
    owners_own = make_schedule(db, make_template(db, tenant, owner, name="Mine"), owner, [owner, manager])
    gone_id, kept_id = schedule.id, owners_own.id  # read before the row goes
    db.delete(manager.memberships[0]); db.commit()   # as memberships.remove_member does
    db.expire_all()
    assert db.get(ReportSchedule, gone_id) is None
    assert db.scalars(select(ReportScheduleRecipient.membership_id)
                      .where(ReportScheduleRecipient.schedule_id == kept_id)).all() == [owner.memberships[0].id]


# --- the real paths, with the app's own session behaviour (no autoflush)

def _with_run(db, schedule):
    db.add(_run(schedule)); db.commit()


def test_remove_member_takes_their_schedules_recipient_rows_and_runs(db, tenant, owner):
    db.autoflush = False
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    theirs = make_schedule(db, make_template(db, tenant, manager), manager, [manager, owner])
    on_owners = make_schedule(db, make_template(db, tenant, owner, name="Mine"), manager, [manager, owner])
    kept = make_schedule(db, make_template(db, tenant, owner, name="Kept"), owner, [owner, manager])
    for s in (theirs, on_owners, kept):
        _with_run(db, s)
    memberships.remove_member(db, scope_for(db, owner, tenant), manager.memberships[0])
    db.expire_all()
    assert [s.id for s in db.scalars(select(ReportSchedule))] == [kept.id]
    assert db.scalars(select(ReportScheduleRecipient.schedule_id)).all() == [kept.id]
    assert db.scalars(select(ReportScheduleRun.schedule_id)).all() == [kept.id]


def test_deleting_an_account_takes_its_schedules_and_recipient_rows(super_admin_client, db, tenant, owner):
    db.autoflush = False
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    theirs = make_schedule(db, make_template(db, tenant, boss), boss, [boss, owner])
    kept = make_schedule(db, make_template(db, tenant, owner, name="Kept"), owner, [owner, boss])
    _with_run(db, theirs)
    assert super_admin_client.delete(f"/api/users/{boss.id}/permanent", headers=CSRF).status_code == 204
    db.expire_all()
    assert [s.id for s in db.scalars(select(ReportSchedule))] == [kept.id]
    assert db.scalars(select(ReportScheduleRecipient.schedule_id)).all() == [kept.id]
    assert _count(db, ReportScheduleRun) == 0


def test_deleting_a_template_takes_its_schedule_recipients_and_runs(db, tenant, owner, manager):
    db.autoflush = False
    gone = make_template(db, tenant, owner)
    schedule = make_schedule(db, gone, owner, [owner, manager])
    other = make_schedule(db, make_template(db, tenant, owner, name="Other"), owner, [owner])
    _with_run(db, schedule)
    templates.delete_template(db, gone)
    db.commit()
    db.expire_all()
    assert [s.id for s in db.scalars(select(ReportSchedule))] == [other.id]
    assert db.scalars(select(ReportScheduleRecipient.schedule_id)).all() == [other.id]
    assert _count(db, ReportScheduleRun) == 0


def test_clear_history_deleting_a_caller_number_template_takes_its_schedule(db, tenant, owner):
    db.autoflush = False
    named = make_template(db, tenant, owner, filters={"caller_number": "+15550001111"})
    plain = make_template(db, tenant, owner, name="Plain")
    make_schedule(db, named, owner, [owner])
    kept = make_schedule(db, plain, owner, [owner])
    assert templates.remove_with_caller_numbers(db, tenant.id) == 1
    db.commit()
    db.expire_all()
    assert [s.id for s in db.scalars(select(ReportSchedule))] == [kept.id]
    assert _count(db, ReportScheduleRecipient) == 1


# --- the rules: who may schedule what, to whom (Task 4)

def body(template_id: int, **kw):
    return ScheduleCreate(**{"template_id": template_id, "every": "week", "at": "08:00", "weekday": 0,
                             "recipients": [], **kw})


def change_body(**kw):
    return ScheduleChange(**{"every": "week", "at": "08:00", "weekday": 0, "recipients": [], **kw})


def test_cannot_schedule_colleagues_private_template(db, tenant, owner, manager):
    private = make_template(db, tenant, owner)
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, manager, tenant), body(template_id=private.id, recipients=[mid(manager)]))
    assert e.value.status_code == 404


def test_all_org_template_cannot_be_scheduled(db, tenant, super_admin):
    everywhere = make_template(db, None, super_admin)                 # tenant_id None: all organisations
    with pytest.raises(HTTPException) as e:
        create(db, resolve_scope(db, super_admin, tenant.id), body(template_id=everywhere.id))
    assert e.value.status_code == 404                                 # not visible in one organisation's scope


def test_all_organisations_view_cannot_schedule(db, tenant, super_admin, owner):
    everywhere = make_template(db, None, super_admin)                 # visible to its owner across every organisation
    with pytest.raises(HTTPException) as e:
        create(db, scope_for(db, super_admin), body(template_id=everywhere.id, recipients=[mid(owner)]))
    assert e.value.status_code == 422 and e.value.detail == "Choose one organisation to schedule a report."
    assert _count(db, ReportSchedule) == 0


def test_recipient_who_cannot_open_the_template_is_refused(db, tenant, owner, manager):
    t = make_template(db, tenant, owner)                              # private
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner), mid(manager)]))
    assert e.value.status_code == 422 and "Manager can't open this template" in e.value.detail


def test_recipient_without_reports_view_cannot_open(db, tenant, owner, staff):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    assert not can_open(db, staff.memberships[0], t)                  # Staff don't hold reports.view
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(staff)]))
    assert e.value.status_code == 422
    assert e.value.detail == "Staff can't open this template. Share it with them first."


def test_sending_to_others_needs_share(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    mine = create(db, scope_of(db, manager, tenant), body(template_id=t.id, recipients=[mid(manager)]))
    assert mine.owner_membership_id == mid(manager)
    with pytest.raises(HTTPException) as e:                           # Managers don't hold reports.share
        create(db, scope_of(db, manager, tenant), body(template_id=t.id, recipients=[mid(manager), mid(owner)]))
    assert e.value.status_code == 403


def test_recipients_are_this_organisations_usable_members(db, tenant, owner, pending, outsider, switched_off):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    for bad in ([], [mid(pending)], [mid(switched_off)], [outsider.memberships[0].id], [999999]):
        with pytest.raises(HTTPException) as e:
            create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=bad))
        assert e.value.status_code == 422
        assert e.value.detail == ("Choose at least one person." if not bad else "Choose people from this organisation.")


def test_a_switched_off_account_is_not_a_recipient(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    manager.is_active = False; db.commit()
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(manager)]))
    assert e.value.status_code == 422 and e.value.detail == "Choose people from this organisation."


def test_fixed_dates_and_month_ranges(db, tenant, owner):
    custom = make_template(db, tenant, owner, filters={"range": "custom", "date_from": "2026-11-01",
                                                       "date_to": "2026-11-07"})
    month = make_template(db, tenant, owner, filters={"range": "last_month"}, name="Month")
    for t, every in ((custom, "month"), (month, "week")):
        with pytest.raises(HTTPException) as e:
            create(db, scope_of(db, owner, tenant), body(template_id=t.id, every=every, recipients=[mid(owner)]))
        assert e.value.status_code == 422
    assert create(db, scope_of(db, owner, tenant), body(template_id=month.id, every="month", recipients=[mid(owner)]))


def test_unreadable_and_missing_department_templates_are_refused_plainly(db, tenant, owner):
    unreadable = make_template(db, tenant, owner, filters={"range": "fortnight"})
    gone_report = make_template(db, tenant, owner, report_key="gone", name="Gone")
    missing = make_template(db, tenant, owner, filters={"departments": ["warehouse"]}, name="Missing")
    for t, detail in ((unreadable, templates.UNREADABLE), (gone_report, templates.UNREADABLE),
                      (missing, templates.MISSING_DEPARTMENT)):
        with pytest.raises(HTTPException) as e:                       # never a pydantic error (T5)
            create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner)]))
        assert e.value.status_code == 422 and e.value.detail == detail


def test_attachment_mode_needs_export_and_domains(db, tenant, owner, manager):
    t = make_template(db, tenant, manager)
    with pytest.raises(HTTPException) as e:                           # no allowed domains yet
        create(db, scope_of(db, manager, tenant), body(template_id=t.id, delivery="attachment",
                                                        recipients=[mid(manager)]))
    assert e.value.status_code == 422 and "allowed email domains" in e.value.detail
    tenant.report_attachment_domains = ["test.com"]; db.commit()
    made = create(db, scope_of(db, manager, tenant), body(template_id=t.id, delivery="attachment", format="xlsx",
                                                         recipients=[mid(manager)]))
    assert (made.delivery, made.format) == ("attachment", "xlsx")
    manager.memberships[0].can_export = False; db.commit()
    with pytest.raises(HTTPException) as e:                           # export off: no reports.schedule at all
        create(db, scope_of(db, manager, tenant), body(template_id=t.id, delivery="attachment",
                                                        recipients=[mid(manager)]))
    assert e.value.status_code == 403 and e.value.detail == "You can't schedule reports."   # step 0


def test_resume_refused_without_share_when_sending_to_others(db, tenant, owner, manager):
    s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), manager,
                      [manager, owner], status="paused", paused_reason="by_owner", next_run_at=None)
    with pytest.raises(HTTPException) as e:                           # Managers don't hold reports.share
        resume(db, scope_of(db, manager, tenant), s, datetime(2026, 11, 24))
    assert e.value.status_code == 403 and e.value.detail == "Sending it to others needs Share report templates."
    assert db.get(ReportSchedule, s.id).status == "paused"


def test_schedule_and_recipient_caps(db, tenant, owner):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    for _ in range(10):
        create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner)]))
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner)]))
    assert e.value.status_code == 409 and e.value.detail == "You have 10 schedules, the most one person can have."
    with pytest.raises(ValidationError):
        ScheduleCreate(template_id=1, every="day", at="08:00", recipients=list(range(1, 22)))
    second = make_member(db, tenant, "owner2@test.com", MemberRole.owner)
    for _ in range(10):                                               # 20 in the organisation now
        create(db, scope_of(db, second, tenant), body(template_id=t.id, recipients=[mid(second)]))
    third = make_member(db, tenant, "owner3@test.com", MemberRole.owner)
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, third, tenant), body(template_id=t.id, recipients=[mid(third)]))
    assert e.value.status_code == 409 and e.value.detail == "This organisation has 20 schedules, the most it can have."


def test_own_schedule_is_404_for_anyone_but_its_owner(db, tenant, owner, admin, super_admin, outsider):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
    assert own_schedule(db, scope_of(db, owner, tenant), s.id) is s
    for who in (admin, super_admin):
        with pytest.raises(HTTPException) as e:
            own_schedule(db, resolve_scope(db, who, tenant.id), s.id)
        assert e.value.status_code == 404 and e.value.detail == "Schedule not found"


def test_schema_refuses_unknown_fields_and_bad_times():
    for bad in ({"tenant_id": 2}, {"at": "24:00"}, {"at": "8:00"}, {"weekday": 7}, {"monthday": 29},
                {"every": "hour"}, {"delivery": "fax"}, {"format": "docx"}, {"template_id": 0}):
        with pytest.raises(ValidationError):
            ScheduleCreate(**{"template_id": 1, "every": "day", "at": "08:00", "recipients": [1], **bad})


def test_create_records_the_version_the_next_run_and_ids_only(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    t.version = 4; db.commit()
    s = create(db, scope_of(db, owner, tenant), body(template_id=t.id, weekday=2,
                                                     recipients=[mid(manager), mid(owner), mid(manager)]))
    assert (s.tenant_id, s.owner_user_id, s.owner_membership_id) == (tenant.id, owner.id, mid(owner))
    assert (s.status, s.template_version) == ("active", 4)
    assert s.next_run_at is not None and s.next_run_at > utcnow() and s.next_run_at.weekday() == 2
    assert sorted(db.scalars(select(ReportScheduleRecipient.membership_id)
                             .where(ReportScheduleRecipient.schedule_id == s.id))) == sorted([mid(owner), mid(manager)])
    [line] = audit_lines(db, "reports.schedule_created")
    assert (line.tenant_id, line.actor_id, line.target_type, line.target_id) == (
        tenant.id, owner.id, "report_schedule", str(s.id))
    assert line.details == {"template_id": t.id, "every": "week", "at": "08:00", "weekday": 2, "monthday": 1,
                            "delivery": "link", "format": "pdf", "recipients": [mid(manager), mid(owner)], "re_added": []}


def test_a_department_limited_scheduler_sends_only_to_themselves(db, tenant, owner, lead, manager):
    t = make_template(db, tenant, owner, share_departments=["support"])
    mine = create(db, scope_of(db, lead, tenant), body(template_id=t.id, recipients=[mid(lead)]))
    assert mine.owner_membership_id == mid(lead)
    options = recipient_options(db, scope_of(db, lead, tenant), t)
    assert [(p.membership_id, p.is_you, p.email) for p in options.people] == [(mid(lead), True, "lead@test.com")]
    with pytest.raises(HTTPException) as e:
        create(db, scope_of(db, lead, tenant), body(template_id=t.id, recipients=[mid(lead), mid(manager)]))
    assert e.value.status_code == 403
    billing = make_template(db, tenant, owner, share_departments=["billing"], name="Billing")
    with pytest.raises(HTTPException) as e:                           # not visible to a support-only lead
        create(db, scope_of(db, lead, tenant), body(template_id=billing.id, recipients=[mid(lead)]))
    assert e.value.status_code == 404


def test_recipient_options_list_usable_members_by_name(db, tenant, owner, manager, staff, pending, outsider):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    options = recipient_options(db, scope_of(db, owner, tenant), t)
    assert [(p.name, p.email, p.is_you, p.can_open) for p in options.people] == [
        ("Manager", "manager@test.com", False, True), ("Owner", "owner@test.com", True, True),
        ("Staff", "staff@test.com", False, False)]               # Owners hold members.view; no pending, no outsider
    assert options.attachments_allowed is False
    tenant.report_attachment_domains = ["test.com"]; db.commit()
    assert recipient_options(db, scope_of(db, owner, tenant), t).attachments_allowed is True
    managers = recipient_options(db, scope_of(db, manager, tenant), t)
    assert [(p.name, p.email) for p in managers.people] == [("Manager", "manager@test.com")]


def test_change_replaces_recipients_and_records_the_version(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    s = make_schedule(db, t, owner, [owner, manager])
    t.version = 7; db.commit()
    changed = change(db, scope_of(db, owner, tenant), s, change_body(every="month", monthday=15, at="09:30",
                                                                      recipients=[mid(owner)]))
    assert (changed.every, changed.monthday, changed.at, changed.template_version) == ("month", 15, "09:30", 7)
    assert changed.next_run_at is not None
    assert db.scalars(select(ReportScheduleRecipient.membership_id)
                      .where(ReportScheduleRecipient.schedule_id == s.id)).all() == [mid(owner)]
    [line] = audit_lines(db, "reports.schedule_changed")
    assert line.details["recipients"] == [mid(owner)] and line.details["template_id"] == t.id


def test_change_keeps_a_paused_schedule_unscheduled(db, tenant, owner):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner], status="paused",
                      paused_reason="by_owner", next_run_at=None)
    changed = change(db, scope_of(db, owner, tenant), s, change_body(recipients=[mid(owner)]))
    assert (changed.status, changed.next_run_at) == ("paused", None)


def test_change_and_resume_refuse_a_template_no_longer_visible(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    s = make_schedule(db, t, manager, [manager], status="paused", paused_reason="by_owner", next_run_at=None)
    t.shares.clear(); db.commit()
    for call in (lambda: change(db, scope_of(db, manager, tenant), s, change_body(recipients=[mid(manager)])),
                 lambda: resume(db, scope_of(db, manager, tenant), s, datetime(2026, 11, 24))):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404
    assert db.get(ReportSchedule, s.id).status == "paused"


def test_pause_then_resume(db, tenant, owner):
    t = make_template(db, tenant, owner)
    s = make_schedule(db, t, owner, [owner], consecutive_failures=2)
    assert PAUSE_REASONS == ("by_owner", "owner_access", "template_hidden", "template_changed",
                             "missing_department", "unreadable", "range", "failures", "no_recipients")
    pause(db, s, "by_owner", actor=owner, actor_role="Owner")
    db.commit()
    assert (s.status, s.paused_reason, s.next_run_at) == ("paused", "by_owner", None)
    [line] = audit_lines(db, "reports.schedule_paused")
    assert line.details == {"template_id": t.id, "reason": "by_owner"} and line.actor_id == owner.id
    with pytest.raises(ValueError):
        pause(db, s, "bored", actor=owner, actor_role="Owner")
    t.version = 3; db.commit()
    now = datetime(2026, 11, 24, 12, 0)
    resumed = resume(db, scope_of(db, owner, tenant), s, now)
    assert (resumed.status, resumed.paused_reason, resumed.consecutive_failures) == ("active", None, 0)
    assert resumed.template_version == 3 and resumed.next_run_at == datetime(2026, 11, 25, 7, 0)
    assert len(audit_lines(db, "reports.schedule_resumed")) == 1


def test_delete_audits_and_removes(db, tenant, owner):
    t = make_template(db, tenant, owner)
    s = make_schedule(db, t, owner, [owner])
    gone = s.id
    delete(db, scope_of(db, owner, tenant), s)
    assert db.get(ReportSchedule, gone) is None
    [line] = audit_lines(db, "reports.schedule_deleted")
    assert line.details == {"template_id": t.id} and line.target_id == str(gone)


def test_send_now_limits(db, tenant, owner):
    t = make_template(db, tenant, owner)
    s = make_schedule(db, t, owner, [owner])
    scope = scope_of(db, owner, tenant)
    now = utcnow()
    request_send_now(db, scope, s, now)
    assert s.send_now_at == now
    request_send_now(db, scope, s, now + timedelta(minutes=1))       # already waiting: nothing more
    assert s.send_now_at == now and len(audit_lines(db, "reports.schedule_send_requested")) == 1
    s.send_now_at = None
    db.add_all(_run(s, manual=True, created_at=now - timedelta(minutes=m)) for m in (5, 10, 20))
    db.add(_run(s, manual=True, created_at=now - timedelta(minutes=90)))  # over an hour ago: not counted
    db.commit()
    with pytest.raises(HTTPException) as e:
        request_send_now(db, scope, s, now)
    assert e.value.status_code == 429
    assert e.value.detail == "Send now works 3 times an hour for each schedule. Try again later."
    pause(db, s, "by_owner", actor=owner, actor_role="Owner"); db.commit()
    with pytest.raises(HTTPException) as e:
        request_send_now(db, scope, s, now)
    assert e.value.status_code == 409 and e.value.detail == "Resume the schedule first."


def test_send_now_limit_across_an_owners_schedules_outlives_a_delete(db, tenant, owner):
    t = make_template(db, tenant, owner)
    scope = scope_of(db, owner, tenant)
    now = utcnow()
    for _ in range(10):
        s = make_schedule(db, t, owner, [owner])
        request_send_now(db, scope, s, now)
        delete(db, scope, s)
    fresh = make_schedule(db, t, owner, [owner])
    with pytest.raises(HTTPException) as e:
        request_send_now(db, scope, fresh, now)
    assert e.value.status_code == 429
    assert e.value.detail == "Send now works 10 times an hour across your schedules. Try again later."


def test_list_own_and_schedule_out(db, tenant, owner, manager):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    other = make_template(db, tenant, owner, name="Other")
    first = make_schedule(db, t, owner, [owner, manager])
    second = make_schedule(db, other, owner, [owner])
    make_schedule(db, t, manager, [manager])                          # someone else's
    scope = scope_of(db, owner, tenant)
    assert [s.id for s in list_own(db, scope, None)] == [first.id, second.id]
    assert [s.id for s in list_own(db, scope, other.id)] == [second.id]
    db.add(_run(first, sent=2)); db.commit()
    out = schedule_out(db, first)
    assert (out.template_name, out.time_zone, out.send_now_pending) == ("Weekly calls", "UTC", False)
    assert out.last_run is not None and (out.last_run.status, out.last_run.sent) == ("sent", 2)
    assert {(r.name, r.is_you, r.can_open) for r in out.recipients} == {("Owner", True, True), ("Manager", False, True)}
    assert schedule_out(db, second).last_run is None


# --- a template edit or a zone change reaches its schedules (Task 9)

def _edit_template(client, template_id, **change):
    t = client.get(f"/api/reports/templates/{template_id}").json()
    return client.patch(f"/api/reports/templates/{template_id}", json={"version": t["version"], **change}, headers=CSRF)


def test_template_edit_by_someone_else_pauses_schedule(admin_client, db, tenant, owner, admin):
    db.autoflush = False
    t = make_template(db, tenant, owner, share_departments=["billing"])
    s = make_schedule(db, t, owner, [owner])
    assert _edit_template(admin_client, t.id, name="Weekly calls (all)").status_code == 200
    db.refresh(s)
    assert (s.status, s.paused_reason, s.next_run_at) == ("paused", "template_changed", None)
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_paused")).one()
    assert (line.actor_id, line.actor_role, line.details) == (
        owner.id, "schedule", {"template_id": t.id, "reason": "template_changed"})


def test_share_change_by_someone_else_pauses_schedule(admin_client, db, tenant, owner):
    db.autoflush = False
    t = make_template(db, tenant, owner, share_departments=["billing"])
    s = make_schedule(db, t, owner, [owner])
    r = admin_client.put(f"/api/reports/templates/{t.id}/shares", json={"roles": [], "departments": []}, headers=CSRF)
    assert r.status_code == 200
    db.refresh(s)
    assert (s.status, s.paused_reason) == ("paused", "template_changed")


def test_owner_edit_keeps_schedule_running(owner_client, db, tenant, owner):
    db.autoflush = False
    t = make_template(db, tenant, owner)
    s = make_schedule(db, t, owner, [owner])
    assert _edit_template(owner_client, t.id, name="Renamed").status_code == 200
    db.refresh(s)
    db.refresh(t)
    assert s.status == "active" and s.template_version == t.version and t.version > 1


def test_owner_share_change_keeps_schedule_running(owner_client, db, tenant, owner):
    db.autoflush = False
    t = make_template(db, tenant, owner, share_departments=["billing"])
    s = make_schedule(db, t, owner, [owner])
    r = owner_client.put(f"/api/reports/templates/{t.id}/shares", json={"roles": [], "departments": []}, headers=CSRF)
    assert r.status_code == 200
    db.refresh(s)
    db.refresh(t)
    assert s.status == "active" and s.template_version == t.version


def test_time_zone_change_moves_next_runs(owner_client, db, tenant, owner):
    db.autoflush = False
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner], every="day", at="08:00")
    s.next_run_at = next_run(s, tenant, utcnow())
    paused = make_schedule(db, make_template(db, tenant, owner), owner, [owner], status="paused",
                           paused_reason="by_owner", next_run_at=None)
    db.commit()
    r = owner_client.put(f"/api/tenants/{tenant.id}", headers=CSRF, json={"time_zone": "Europe/London"})
    assert r.status_code == 200
    db.refresh(s)
    db.refresh(paused)
    local = s.next_run_at.replace(tzinfo=UTC).astimezone(ZoneInfo("Europe/London"))
    assert local.strftime("%H:%M") == "08:00" and s.next_run_at > utcnow()
    assert paused.next_run_at is None and paused.status == "paused"


def test_re_adding_someone_who_stopped_is_audited(db, tenant, owner, manager):
    s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner, manager])
    rid = db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.membership_id == mid(manager)))
    unsubscribe(db, manager, rid, request=None)
    change(db, scope_of(db, owner, tenant), s, ScheduleChange(every="week", at="08:00",
                                                               recipients=[mid(owner), mid(manager)]))
    assert last_audit(db, "reports.schedule_changed").details["re_added"] == [mid(manager)]


def test_adding_someone_who_never_stopped_lists_nobody_re_added(db, tenant, owner, manager):
    s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner])
    change(db, scope_of(db, owner, tenant), s, ScheduleChange(every="week", at="08:00",
                                                               recipients=[mid(owner), mid(manager)]))
    assert last_audit(db, "reports.schedule_changed").details["re_added"] == []


def test_option_without_a_full_name_shows_the_address_only_to_members_view(db, tenant, owner, staff):
    from backend.models import Role

    sharer = Role(tenant_id=tenant.id, name="Sharers", caps=["reports.view", "reports.schedule", "reports.share"],
                  is_builtin=False)
    db.add(sharer)
    db.commit()
    sharing = make_member(db, tenant, "sharer@test.com", sharer)
    t = make_template(db, tenant, owner, share_departments=["billing"])
    staff.full_name = ""
    db.commit()
    named = lambda who: next(p.name for p in recipient_options(db, scope_of(db, who, tenant), t).people
                             if p.membership_id == mid(staff))
    assert named(owner) == staff.email          # an Owner holds members.view
    assert named(sharing) == "A colleague"      # a sharer without members.view doesn't


def test_last_run_carries_its_reason(db, tenant, owner):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
    row = _run(s, reason="no_tls", sent=0, skipped=1, failed=0)
    row.status = "skipped"
    db.add(row); db.commit()
    last = schedule_out(db, s).last_run
    assert (last.status, last.reason) == ("skipped", "no_tls")


def test_recipient_options_name_the_organisation_and_its_zone(db, tenant, owner, super_admin):
    """The dialog's time-zone hint: for an operator naming an organisation too, never their own."""
    tenant.time_zone = "Asia/Dubai"; db.commit()
    t = make_template(db, tenant, owner)
    for who in (owner, super_admin):
        options = recipient_options(db, scope_of(db, who, tenant), t)
        assert (options.organisation, options.time_zone) == (tenant.name, "Asia/Dubai")


def test_a_caller_report_template_cannot_be_opened_by_a_recipient_without_calls_view(db, tenant, owner, manager):
    from backend.permissions import Cap
    from tests.test_roles import custom_role

    role = custom_role(db, tenant, "Report reader", Cap.REPORTS_VIEW)
    reader = make_member(db, tenant, "reader@test.com", role)
    reader.full_name = "Reader"; db.commit()
    t = make_template(db, tenant, owner, share_departments=["billing"], role_ids=[role.id], report_key="top_callers")
    can_open = {p.name: p.can_open for p in recipient_options(db, scope_of(db, owner, tenant), t).people}
    assert (can_open["Reader"], can_open["Manager"]) == (False, True)  # F8: hidden from them, as the report is
