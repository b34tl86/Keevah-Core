"""The tables behind scheduled report emails (Project 3): one run per period, and nothing outlives what it hangs on."""
from datetime import date, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from backend.database import run_migrations
from backend.models import (
    MemberRole,
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
)
from backend.services import memberships
from backend.services.reports import templates
from tests.conftest import make_member
from tests.report_helpers import scope_for
from tests.schedule_helpers import make_schedule, make_template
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
