"""Scheduled report emails (Project 3, Task 7): claiming due schedules once, re-checking the owner at every run,
pausing or skipping, and recording each run. Sessions use the app's settings (autoflush and expire_on_commit off)."""
import os
import time
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from backend.database import Base, get_engine, utcnow
from backend.models import (
    MemberRole,
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
    ReportTemplateShare,
)
from backend.services import identity
from backend.services.reports import export_jobs, exports
from backend.services.reports.schedules import (
    PAUSE_AFTER_FAILURES,
    Claim,
    claim,
    claim_due,
    fail_interrupted,
    finish_run,
    pause,
    prepare_run,
)
from tests.conftest import make_member
from tests.report_helpers import audit_lines
from tests.schedule_helpers import (
    apply_change,
    build_org,
    last_audit,
    make_schedule,
    make_template,
    mid,
)


@pytest.fixture
def db(engine):
    with Session(engine, autoflush=False, expire_on_commit=False) as session:  # as the app's SessionLocal
        yield session


@pytest.fixture
def org(db, tenant, owner):
    return build_org(db, tenant, owner)


def runs(db, schedule_id=None):
    query = select(ReportScheduleRun).order_by(ReportScheduleRun.id)
    if schedule_id is not None:
        query = query.where(ReportScheduleRun.schedule_id == schedule_id)
    return list(db.scalars(query.execution_options(populate_existing=True)))


# --- claiming
def test_schedule_claim_is_conditional(db, org):
    s = org.schedule
    assert claim(db, s.id, s.next_run_at, datetime(2026, 11, 25, 4), manual=False) is True
    assert claim(db, s.id, datetime(2026, 11, 24, 4), datetime(2026, 11, 25, 4), manual=False) is False


def test_two_sessions_never_claim_the_same_period(tmp_path):
    """Two ticks on their own connections: the one that read the old time second loses the compare-and-set."""
    eng = get_engine(f"sqlite:///{tmp_path / 'race.db'}")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False, expire_on_commit=False) as setup:
        from tests.conftest import make_tenant

        t = make_tenant(setup)
        o = make_member(setup, t, "owner@race.com", MemberRole.owner)
        s = build_org(setup, t, o).schedule
    first = Session(eng, autoflush=False, expire_on_commit=False)
    second = Session(eng, autoflush=False, expire_on_commit=False)
    try:
        old_a = first.get(ReportSchedule, s.id).next_run_at
        old_b = second.get(ReportSchedule, s.id).next_run_at  # both read the same due time
        assert claim(first, s.id, old_a, datetime(2026, 11, 25, 4), manual=False) is True
        assert claim(second, s.id, old_b, datetime(2026, 11, 25, 4), manual=False) is False
    finally:
        first.close()
        second.close()
        eng.dispose()


def test_restart_does_not_double_send(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    assert plan.period_first == date(2026, 11, 23)
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None  # same period
    assert db.scalar(select(func.count()).select_from(ReportScheduleRun)) == 1


def test_downtime_sends_latest_period_only(db, org):
    org.schedule.next_run_at = datetime(2026, 11, 20, 4); db.commit()
    claims = claim_due(db, datetime(2026, 11, 24, 10, 0))
    assert claims == [Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)]
    db.refresh(org.schedule)
    assert org.schedule.next_run_at == datetime(2026, 11, 25, 4)
    assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []


def test_claim_and_its_run_row_commit_together(db, org):
    """T3: the period is never advanced past without a row, so a crash after the claim still leaves a trace."""
    [c] = claim_due(db, datetime(2026, 11, 24, 10, 0))
    db.rollback()  # whatever the tick does next, the claim and its row are already in the database
    [row] = runs(db)
    assert (row.id, row.status, row.manual, row.intended_at) == (c.run_id, "sending", False, datetime(2026, 11, 24, 4))
    assert (row.period_first_day, row.period_last_day) == (date(2026, 11, 23), date(2026, 11, 23))
    plan = prepare_run(db, c)
    assert plan.run_id == row.id and len(runs(db)) == 1  # the claim's own row, not a second one


def test_a_period_already_recorded_is_claimed_past_without_a_second_row(db, org):
    prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))  # this period went already
    assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []
    db.refresh(org.schedule)
    assert org.schedule.next_run_at == datetime(2026, 11, 25, 4)  # moved on, so it isn't due every tick
    assert len(runs(db)) == 1


def test_send_now_is_its_own_claim_beside_the_scheduled_one(db, org):
    org.schedule.send_now_at = datetime(2026, 11, 24, 9, 0); db.commit()
    now = datetime(2026, 11, 24, 10, 0)
    claims = claim_due(db, now)
    assert claims == [Claim(org.schedule.id, datetime(2026, 11, 24, 4), False), Claim(org.schedule.id, now, True)]
    db.refresh(org.schedule)
    assert org.schedule.send_now_at is None
    assert [(r.manual, r.period_first_day) for r in runs(db)] == [(False, date(2026, 11, 23)),
                                                                  (True, date(2026, 11, 23))]
    assert claim_due(db, now) == []


def test_claim_due_leaves_paused_and_future_schedules(db, org):
    later = make_schedule(db, org.template, org.owner, [org.owner], next_run_at=datetime(2026, 11, 25, 4))
    paused = make_schedule(db, org.template, org.owner, [org.owner], status="paused", paused_reason="by_owner",
                           next_run_at=None, send_now_at=datetime(2026, 11, 24, 9))
    assert [c.schedule_id for c in claim_due(db, datetime(2026, 11, 24, 10, 0))] == [org.schedule.id]
    assert db.get(ReportSchedule, later.id, populate_existing=True).next_run_at == datetime(2026, 11, 25, 4)
    assert db.get(ReportSchedule, paused.id, populate_existing=True).send_now_at == datetime(2026, 11, 24, 9)


def test_plan_holds_what_the_sender_needs(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    assert (plan.schedule_id, plan.tenant_id, plan.template_id, plan.report_key) == (
        org.schedule.id, org.tenant.id, org.template.id, "call_detail")
    assert (plan.owner_user_id, plan.owner_name, plan.organisation, plan.template_name) == (
        org.owner.id, "Owner", "Test Corp", org.template.name)
    assert (plan.period_first, plan.period_last, plan.period_label) == (date(2026, 11, 23), date(2026, 11, 23),
                                                                        "23 Nov 2026")
    assert (plan.intended_at, plan.delivery, plan.fmt, plan.manual) == (datetime(2026, 11, 24, 4), "link", "pdf",
                                                                        False)
    assert plan.recipients == (mid(org.owner, org.tenant),) and plan.epoch == 0
    assert runs(db)[0].status == "sending"


# --- the owner, re-checked at every run
def test_worker_skips_disabled_operator_owner(db, org, super_admin):
    s = make_schedule(db, make_template(db, org.tenant, super_admin, share_departments=["billing"]),
                      super_admin, [org.owner])
    super_admin.is_active = False; db.commit()
    assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
    db.refresh(s)
    assert (s.status, s.paused_reason) == ("paused", "owner_access")
    line = last_audit(db, "reports.schedule_paused")
    assert line.actor_id == super_admin.id and line.actor_role == "schedule"
    assert line.details == {"template_id": s.template_id, "reason": "owner_access"}


def test_operator_owner_still_runs(db, org, super_admin):
    s = make_schedule(db, make_template(db, org.tenant, super_admin, share_departments=["billing"]),
                      super_admin, [org.owner])
    plan = prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False))
    assert plan is not None and plan.recipients == (mid(org.owner, org.tenant),)


def test_inactive_tenant_sends_nothing_even_for_operator(db, org, super_admin):
    s = make_schedule(db, make_template(db, org.tenant, super_admin, share_departments=["billing"]),
                      super_admin, [org.owner])
    org.tenant.is_active = False; db.commit()
    assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
    run = db.scalars(select(ReportScheduleRun).where(ReportScheduleRun.schedule_id == s.id)).one()
    assert (run.status, run.reason) == ("skipped", "organisation_off")
    assert db.get(ReportSchedule, s.id).status == "active"
    assert last_audit(db, "reports.schedule_skipped").details["reason"] == "organisation_off"


@pytest.mark.parametrize("change", ["membership_off", "account_off", "role_staff", "export_off_attachment",
                                    "share_lost_with_others"])
def test_schedule_pauses_when_owner_deactivated_or_downgraded(db, org, change):
    m = make_member(db, org.tenant, "mgr@test.com", MemberRole.admin)   # an Admin: holds reports.share
    to = [m, org.owner] if change == "share_lost_with_others" else [m]
    s = make_schedule(db, make_template(db, org.tenant, m, share_departments=["billing"]), m, to,
                      delivery="attachment")
    apply_change(db, m, change)
    assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
    db.refresh(s)
    assert (s.status, s.paused_reason, s.next_run_at) == ("paused", "owner_access", None)


def test_unchanged_admin_owner_runs(db, org):
    m = make_member(db, org.tenant, "mgr@test.com", MemberRole.admin)
    s = make_schedule(db, make_template(db, org.tenant, m, share_departments=["billing"]), m, [m, org.owner],
                      delivery="attachment")
    assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is not None


def test_schedule_pauses_when_template_unshared_from_owner(db, org, manager):
    t = make_template(db, org.tenant, org.owner, share_departments=["billing"])
    s = make_schedule(db, t, manager, [manager])
    db.execute(delete(ReportTemplateShare).where(ReportTemplateShare.template_id == t.id)); db.commit()
    assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, s.id).paused_reason == "template_hidden"


def test_version_mismatch_pauses_at_run(db, org):
    org.template.version += 1; db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "template_changed"


def test_schedule_pauses_when_template_names_removed_department(db, org):
    org.template.filters = {"range": "yesterday", "departments": ["sales"]}; db.commit()   # no such department
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "missing_department"


def test_schedule_pauses_when_template_is_unreadable(db, org):
    org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}; db.commit()  # Project 1's Unreadable
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "unreadable"


def test_unreadable_custom_range_is_unreadable_not_range(db, org):
    """T5: the filters are read before any range check, so a broken template never shows up as a range problem."""
    org.template.filters = {"range": "custom", "outcomes": ["no-such-outcome"]}; db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "unreadable"


def test_schedule_pauses_when_range_no_longer_fits(db, org):
    org.template.filters = {"range": "last_month"}; db.commit()  # a daily schedule can't send last month
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "range"


def test_schedule_with_no_recipients_pauses(db, org):
    db.execute(delete(ReportScheduleRecipient)); db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "no_recipients"


def test_a_claimed_run_that_pauses_is_recorded_as_skipped(db, org):
    org.template.version += 1; db.commit()
    [c] = claim_due(db, datetime(2026, 11, 24, 10, 0))
    assert prepare_run(db, c) is None
    [row] = runs(db)
    assert (row.status, row.reason) == ("skipped", "template_changed") and row.finished_at is not None


def test_gone_schedule_is_none(db, org):
    db.delete(org.schedule); db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None


# --- finishing
def test_three_failed_runs_pause(db, org):
    assert PAUSE_AFTER_FAILURES == 3
    for day in (24, 25, 26):
        plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, day, 4), False))
        finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
    s = db.get(ReportSchedule, org.schedule.id)
    assert (s.status, s.paused_reason, s.consecutive_failures) == ("paused", "failures", 3)


def test_finish_run_statuses_and_counter(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
    assert db.get(ReportSchedule, org.schedule.id).consecutive_failures == 1
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 25, 4), False))
    finish_run(db, plan.run_id, sent=1, skipped=1, failed=1)
    s = db.get(ReportSchedule, org.schedule.id)
    assert s.consecutive_failures == 0 and s.last_run_at is not None
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 26, 4), False))
    finish_run(db, plan.run_id, sent=0, skipped=2, failed=0)
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 27, 4), False))
    finish_run(db, plan.run_id, sent=3, skipped=0, failed=0, reason="no_tls")
    assert [(r.status, r.sent, r.skipped, r.failed, r.reason) for r in runs(db)] == [
        ("failed", 0, 0, 1, None), ("sent", 1, 1, 1, None), ("skipped", 0, 2, 0, None), ("failed", 3, 0, 0, "no_tls")]
    assert all(r.finished_at is not None for r in runs(db))
    assert db.get(ReportSchedule, org.schedule.id).consecutive_failures == 1


def test_finish_run_on_a_deleted_run_ends_quietly(db, org):
    """T14: the template went (or the organisation was erased) mid-run."""
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    db.execute(delete(ReportScheduleRun)); db.commit()
    finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
    assert db.get(ReportSchedule, org.schedule.id, populate_existing=True).consecutive_failures == 0


def test_finish_run_twice_counts_once(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
    finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
    assert db.get(ReportSchedule, org.schedule.id, populate_existing=True).consecutive_failures == 1


# --- after a restart
def test_interrupted_runs_fail_without_making_folders(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    assert fail_interrupted(db, utcnow() + timedelta(minutes=30)) == 0  # still within its hour
    assert fail_interrupted(db, utcnow() + timedelta(hours=2)) == 1
    run = db.get(ReportScheduleRun, plan.run_id, populate_existing=True)
    assert (run.status, run.reason) == ("failed", "interrupted") and run.finished_at is not None
    assert db.get(ReportSchedule, org.schedule.id, populate_existing=True).consecutive_failures == 1
    line = last_audit(db, "reports.schedule_failed")
    assert line.details["reason"] == "interrupted" and line.actor_role == "schedule"
    assert not (identity.data_home() / exports.FOLDER).exists()  # T18: recovery never creates the folders
    assert fail_interrupted(db, utcnow() + timedelta(hours=2)) == 0


def test_leftover_schedule_files_go_with_the_existing_sweep(db, org, engine):
    """T18: no sweep of its own; Project 2's hourly orphan sweep removes a schedule file a crash left."""
    leftover = exports.exports_dir(org.tenant.id) / "schedule-abc.csv"; leftover.write_text("x")
    os.utime(leftover, (time.time() - 7200,) * 2)
    from sqlalchemy.orm import sessionmaker

    export_jobs.sweep(sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    assert not leftover.exists()


# --- fix round 1
def test_owner_pausing_between_claim_and_run_sends_nothing(db, org):
    [c] = claim_due(db, datetime(2026, 11, 24, 10, 0))
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    pause(db, s, "by_owner", actor=org.owner, actor_role="owner"); db.commit()
    org.template.version += 1; db.commit()  # a check that would fail too, if it ran
    assert prepare_run(db, c) is None
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert (s.status, s.paused_reason) == ("paused", "by_owner")
    [row] = runs(db)
    assert (row.status, row.reason) == ("skipped", "by_owner") and row.finished_at is not None
    assert len(audit_lines(db, "reports.schedule_paused")) == 1  # the owner's own, no second line


def test_a_run_claimed_long_ago_but_started_now_is_not_interrupted(db, org):
    [c] = claim_due(db, datetime(2026, 11, 24, 10, 0))
    db.execute(update(ReportScheduleRun).values(created_at=utcnow() - timedelta(hours=2))); db.commit()  # a long tick
    plan = prepare_run(db, c)
    assert fail_interrupted(db, utcnow()) == 0
    assert db.get(ReportScheduleRun, plan.run_id, populate_existing=True).status == "sending"


def test_unreadable_template_pauses_in_the_claim_itself(db, org):
    org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}; db.commit()
    assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert (s.status, s.paused_reason, s.next_run_at) == ("paused", "unreadable", None)
    assert runs(db) == []
    [line] = audit_lines(db, "reports.schedule_paused")
    assert line.details == {"template_id": org.template.id, "reason": "unreadable"} and line.actor_role == "schedule"


def test_organisation_off_with_unreadable_template_leaves_no_row_in_the_way(db, org):
    """No guessed days: a row on the run's own local day would take the next period's place in the unique index."""
    org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}
    org.tenant.is_active = False; db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert runs(db) == [] and last_audit(db, "reports.schedule_skipped").details["reason"] == "organisation_off"
    org.template.filters = {"range": "yesterday"}
    org.tenant.is_active = True; db.commit()
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 25, 4), False))
    assert plan is not None and plan.period_first == date(2026, 11, 24)


def test_fail_interrupted_survives_a_run_without_its_schedule(db, org):
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    db.commit()
    db.execute(text("PRAGMA foreign_keys=OFF"))
    try:
        db.execute(text("DELETE FROM report_schedules WHERE id = :id"), {"id": org.schedule.id}); db.commit()
    finally:
        db.execute(text("PRAGMA foreign_keys=ON"))
    assert fail_interrupted(db, utcnow() + timedelta(hours=2)) == 1
    assert db.get(ReportScheduleRun, plan.run_id, populate_existing=True).reason == "interrupted"


def test_an_owner_without_a_full_name_is_a_colleague_in_the_email_never_an_address(db, org):
    org.owner.full_name = ""
    db.commit()
    plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
    assert plan.owner_name == "A colleague"


# --- final review fixes
def test_pausing_drops_a_pending_send_now(db, org):
    from backend.services.reports.schedules import schedule_out

    org.schedule.send_now_at = datetime(2026, 11, 24, 9, 0); db.commit()
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    pause(db, s, "by_owner", actor=org.owner, actor_role="owner"); db.commit()
    assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert s.send_now_at is None and schedule_out(db, s).send_now_pending is False


def test_after_resume_a_dropped_send_now_waits_for_the_next_slot(db, org):
    from backend.services.reports.schedules import resume
    from tests.schedule_helpers import scope_of

    org.schedule.send_now_at = datetime(2026, 11, 24, 9, 0); db.commit()
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    pause(db, s, "by_owner", actor=org.owner, actor_role="owner"); db.commit()
    resume(db, scope_of(db, org.owner, org.tenant), s, datetime(2026, 11, 24, 10, 0))
    assert claim_due(db, datetime(2026, 11, 24, 10, 1)) == []  # nothing at once
    assert claim_due(db, datetime(2026, 11, 25, 4, 0)) == [Claim(s.id, datetime(2026, 11, 25, 4), False)]


def test_unreadable_template_with_a_send_now_pauses_once(db, org):
    org.schedule.send_now_at = datetime(2026, 11, 24, 9, 0)
    org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}; db.commit()
    assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []
    assert len(audit_lines(db, "reports.schedule_paused")) == 1
    assert db.get(ReportSchedule, org.schedule.id, populate_existing=True).send_now_at is None


def test_organisation_off_closes_the_claims_row_even_when_the_template_turned_unreadable(db, org):
    [c] = claim_due(db, datetime(2026, 11, 24, 10, 0))
    org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}
    org.tenant.is_active = False; db.commit()
    assert prepare_run(db, c) is None
    [row] = runs(db)
    assert (row.id, row.status, row.reason) == (c.run_id, "skipped", "organisation_off")
    assert row.finished_at is not None


# --- Project 5, Task 4: custom templates
def test_stale_custom_template_pauses_its_schedule(db, org):
    """A definition that no longer reads is StaleDefinition, an Unreadable: the schedule pauses as for any other."""
    org.template.report_key = "custom"
    org.template.definition = {"columns": [{"field": "removed_in_an_upgrade"}]}
    db.commit()
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "unreadable"


def test_a_custom_template_its_owner_cant_run_pauses_for_owner_access(db, org, monkeypatch):
    from backend.services.reports import custom
    from backend.services.reports.refusals import CALLER_GROUP_NEEDS, CallerGroupRefused

    org.template.report_key = "custom"
    org.template.definition = {"columns": [{"field": "started_at"}], "group_by": "caller", "layout": "summary"}
    db.commit()
    monkeypatch.setattr(custom, "refusal", lambda scope, d: CallerGroupRefused(CALLER_GROUP_NEEDS))
    assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
    assert db.get(ReportSchedule, org.schedule.id).paused_reason == "owner_access"
