"""Scheduled report emails (Project 3, Task 8): each recipient gets their own copy, built in their own access now,
through the render pool, by TLS mail only. Sessions use the app's settings (autoflush and expire_on_commit off)."""
import asyncio
import csv
import io
import json
import threading
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.config import settings
from backend.models import AuditEvent, MemberRole, ReportSchedule, ReportScheduleRecipient, Role
from backend.schemas.reports import ReportRequest
from backend.services import email_service, roles
from backend.services.email_service import SmtpConfig
from backend.services.reports import render, schedules
from backend.services.reports.exports import exports_dir
from backend.services.reports.filters import mask_number
from backend.services.reports.render import RenderOutcome
from backend.services.reports.schedules import dispatch_due
from backend.services.reports.worker import PoolStopped, RenderCrashed, RenderTimeout
from tests.conftest import make_call_log, make_member
from tests.schedule_helpers import (
    CountingExecutor,
    erase_now,
    last_audit,
    latest_run,
    make_schedule,
    make_template,
    mid,
    one,
    sent_line,
    skipped_line,
)

NOW = datetime(2026, 11, 24, 4, 0, 30)


@pytest.fixture
def db(engine):
    with Session(engine, autoflush=False, expire_on_commit=False) as session:  # as the app's SessionLocal
        yield session


@pytest.fixture
def org(db, engine, tenant, owner):
    tenant.time_zone = "Asia/Dubai"
    tenant.report_attachment_domains = ["allowed.test"]
    db.commit()
    full = make_member(db, tenant, "full@allowed.test", MemberRole.manager)  # first: its copy is always built first
    billing_only = make_member(db, tenant, "billing@allowed.test", MemberRole.manager, departments=["billing"])
    readers = Role(tenant_id=tenant.id, name="Report readers", caps=["reports.view", "reports.export"],
                   is_builtin=False)
    db.add(readers)
    db.commit()
    no_calls = make_member(db, tenant, "nocalls@allowed.test", readers)
    no_export = make_member(db, tenant, "noexport@allowed.test", MemberRole.manager, can_export=False)
    outside = make_member(db, tenant, "ann@gmail.test", MemberRole.manager)
    template = make_template(db, tenant, owner, share_departments=["billing"], role_ids=[readers.id],
                             filters={"range": "yesterday"})
    for department in ("billing", "support"):  # 23 Nov 2026, 10:00 in Dubai
        make_call_log(db, tenant, department=department, caller_id="+971501234567",
                      callback_number="+971509876543", started_at=datetime(2026, 11, 23, 6, 0))
    recipients = [full, billing_only, no_calls, no_export, outside]
    schedule = make_schedule(db, template, owner, recipients, at="08:00", delivery="attachment", format="csv",
                             next_run_at=datetime(2026, 11, 24, 4))
    return SimpleNamespace(db=db, engine=engine, tenant=tenant, owner=owner, template=template, schedule=schedule,
                           full=full, billing_only=billing_only, no_calls=no_calls, no_export=no_export,
                           outside=outside, recipients=recipients)


@pytest.fixture
def mail(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: SmtpConfig(
        "smtp.test", 587, None, None, "no-reply@test.keevah.ai", use_tls=True))

    def send(config, to, subject, text, html, attachments=None):
        sent.append({"to": to, "subject": subject, "text": text, "html": html,
                     "files": [(a.filename, a.path.read_bytes()) for a in attachments or []]})
        return True, "Email sent successfully"
    monkeypatch.setattr(email_service, "send_email_sync", send)
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.test")
    return sent


class FakePool:
    started = True

    def __init__(self, size=None, on_run=None, error=None):
        self.calls, self.size, self.on_run, self.error = [], size, on_run, error

    async def run(self, spec, out_path):
        self.calls.append((spec, out_path))
        if self.error is not None:
            error = self.error(len(self.calls)) if callable(self.error) else self.error
            if error is not None:
                raise error
        out_path.write_bytes(b"x" * self.size if self.size is not None else b"rows\n")
        if self.on_run is not None:
            self.on_run(len(self.calls))
        return RenderOutcome(rows=1, truncated=False)


class InlinePool:
    """Builds in this process, with the test's database, as Project 2's render tests do."""
    started = True

    async def run(self, spec, out_path):
        return render.render_to_file(spec, out_path)


@pytest.fixture
def fake_pool():
    return FakePool()


@pytest.fixture
def inline_pool(engine, monkeypatch):
    monkeypatch.setattr(render, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    return InlinePool()


async def run(org, pool) -> int:
    return await dispatch_due(NOW, session_factory=sessionmaker(bind=org.engine, autoflush=False,
                                                                expire_on_commit=False), pool=pool)


# --- the brief's tests
async def test_scheduled_report_renders_in_each_recipients_scope(org, mail, inline_pool):
    await run(org, inline_pool)
    csv_of = {m["to"]: m["files"][0][1].decode("utf-8-sig") for m in mail if m["files"]}
    assert "Billing" in csv_of["billing@allowed.test"] and "Support" not in csv_of["billing@allowed.test"]
    assert "Support" in csv_of["full@allowed.test"]
    assert "Summary" in csv_of["full@allowed.test"].splitlines()[0]          # calls.view: the column is there
    assert "Summary" not in csv_of["nocalls@allowed.test"].splitlines()[0]   # no calls.view: no summary column
    assert all("+971501234567" not in text and "+971509876543" not in text for text in csv_of.values())
    assert mask_number("+971501234567") in csv_of["full@allowed.test"]      # masked, not just missing
    assert mask_number("+971509876543") in csv_of["full@allowed.test"]


async def test_each_recipient_gets_their_own_spec(org, mail, fake_pool):
    await run(org, fake_pool)
    specs = {s.user_id: s for s, _ in fake_pool.calls}
    assert specs[org.billing_only.id].membership_id == mid(org.billing_only)
    assert {s.tenant_id for s in specs.values()} == {org.tenant.id}
    attached = {org.full.id, org.billing_only.id, org.no_calls.id}          # export and an allowed domain
    assert {u for u, s in specs.items() if s.mask_forced} == attached        # every attachment masked
    assert {s.fmt for s in specs.values()} == {"csv"}                        # the schedule's format; links count by CSV
    req = ReportRequest.model_validate_json(specs[org.full.id].request_json)
    assert (req.filters.range, req.filters.date_from, req.filters.date_to) == \
        ("custom", date(2026, 11, 23), date(2026, 11, 23))


async def test_attachment_withheld_from_recipient_without_export(org, mail, fake_pool):
    await run(org, fake_pool)
    email = one(mail, "noexport@allowed.test")
    assert email["files"] == [] and "Open it in Keevah" in email["text"]
    assert sent_line(org, "noexport@allowed.test").details["downgraded"] == "no_export"


async def test_attachment_not_sent_outside_allowed_domains(org, mail, fake_pool):
    await run(org, fake_pool)
    assert one(mail, "ann@gmail.test")["files"] == []
    assert sent_line(org, "ann@gmail.test").details["downgraded"] == "domain"


async def test_attachment_domain_match_is_exact_and_case_insensitive(org, mail, fake_pool, db):
    org.full.email = "Full@ALLOWED.test"; org.outside.email = "ann@mail.allowed.test"; db.commit()
    await run(org, fake_pool)
    assert one(mail, "Full@ALLOWED.test")["files"] and not one(mail, "ann@mail.allowed.test")["files"]


async def test_deactivated_member_not_emailed(org, mail, fake_pool, db):
    org.full.memberships[0].is_active = False; db.commit()
    await run(org, fake_pool)
    assert not [m for m in mail if m["to"] == "full@allowed.test"]
    assert skipped_line(org, mid(org.full)).details["reason"] == "inactive"


async def test_role_change_removing_reports_view_drops_recipient(org, mail, fake_pool, db):
    roles.assign(org.full.memberships[0], roles.builtin(db, "staff")); db.commit()
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.full)).details["reason"] == "no_reports_view"


async def test_recipient_whose_template_refuses_is_skipped(org, mail, fake_pool, db):
    org.template.filters = {"range": "yesterday", "departments": ["support"]}; db.commit()  # billing_only: OutsideDepartments
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.billing_only)).details["reason"] == "no_access"
    assert one(mail, "full@allowed.test")  # the others still get theirs


async def test_all_recipients_skipped_is_not_a_failure(org, mail, fake_pool, db):
    for m in org.recipients:
        roles.assign(m.memberships[0], roles.builtin(db, "staff"))
    db.commit()
    await run(org, fake_pool)
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert (latest_run(db).status, s.consecutive_failures, s.status) == ("skipped", 0, "active")


async def test_report_email_refused_without_tls(org, mail, fake_pool, db, monkeypatch):
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: SmtpConfig(
        "smtp.test", 587, None, None, "x@test", use_tls=False))
    await run(org, fake_pool)
    assert mail == [] and fake_pool.calls == []                # nothing built either
    assert (latest_run(db).status, latest_run(db).reason) == ("failed", "no_tls")
    assert last_audit(db, "reports.schedule_failed").details["reason"] == "no_tls"


async def test_oversize_attachment_falls_back_to_link(org, mail, monkeypatch):
    await run(org, FakePool(size=10 * 1024 * 1024 + 1))
    assert one(mail, "full@allowed.test")["files"] == []
    assert sent_line(org, "full@allowed.test").details["downgraded"] == "too_large"


async def test_attachment_file_name_is_key_and_time_only(org, mail, fake_pool):
    await run(org, fake_pool)
    assert one(mail, "full@allowed.test")["files"][0][0] == "call-detail-20261124-040000.csv"


async def test_sent_files_are_deleted_after_each_send(org, mail, fake_pool):
    await run(org, fake_pool)
    assert fake_pool.calls and not any(path.exists() for _, path in fake_pool.calls)
    assert list(exports_dir(org.tenant.id).glob("schedule-*")) == []


async def test_attachment_rebuilt_when_erase_runs_during_build(org, mail, db, engine):
    pool = FakePool(on_run=lambda n: n == 1 and erase_now(engine, org.tenant.id))  # an erase during the first build
    await run(org, pool)
    first, again = pool.calls[0][0], pool.calls[1][0]
    assert again.user_id == first.user_id and again.epoch == first.epoch + 1   # rebuilt with the new epoch
    assert len([m for m in mail if m["files"]]) == 3                           # and still sent, once each


async def test_erase_during_both_builds_skips_recipient(org, mail, db, engine):
    pool = FakePool(on_run=lambda n: n in (1, 2) and erase_now(engine, org.tenant.id))
    await run(org, pool)
    assert pool.calls[0][0].user_id == pool.calls[1][0].user_id == org.full.id
    assert skipped_line(org, mid(org.full)).details["reason"] == "erased_during_build"
    assert not [m for m in mail if m["to"] == "full@allowed.test"]             # nothing sent to them at all
    assert not any(path.exists() for _, path in pool.calls)


async def test_erase_between_render_and_send_rebuilds(org, mail, fake_pool, db, engine, monkeypatch):
    original, erased = schedules.format_report_email, []

    def erase_then_format(**kw):                                               # runs after the render, before the send
        if kw["attachment_format"] and not erased:                             # the first attachment: full's
            erased.append(erase_now(engine, org.tenant.id))
        return original(**kw)
    monkeypatch.setattr(schedules, "format_report_email", erase_then_format)
    await run(org, fake_pool)
    first, again = fake_pool.calls[0][0], fake_pool.calls[1][0]
    assert again.user_id == first.user_id == org.full.id and again.epoch == first.epoch + 1
    assert len([m for m in mail if m["to"] == "full@allowed.test"]) == 1       # the rebuilt copy, once


async def test_schedule_send_audited_per_recipient_in_owners_name(org, mail, fake_pool, db):
    org.template.filters = {"range": "yesterday", "caller_number": "+971501234567"}; db.commit()
    await run(org, fake_pool)
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_sent")).all()
    assert len(lines) == 5 and {l.actor_id for l in lines} == {org.owner.id}
    assert {l.actor_role for l in lines} == {"schedule"}
    assert {l.details["delivery"] for l in lines} == {"attachment", "link"}
    assert all("+971501234567" not in json.dumps(l.details) for l in lines)
    assert lines[0].details["period"] == {"from": "2026-11-23", "to": "2026-11-23"}


async def test_recipient_membership_in_another_organisation_is_skipped(org, mail, fake_pool, db, outsider):
    row = db.scalars(select(ReportScheduleRecipient).where(ReportScheduleRecipient.membership_id == mid(org.full))).one()
    row.membership_id = outsider.memberships[0].id; db.commit()                # the database allows it; only create checks
    await run(org, fake_pool)
    assert skipped_line(org, outsider.memberships[0].id).details["reason"] == "inactive"
    assert not [m for m in mail if m["to"] == outsider.email]


async def test_dispatch_holds_no_default_executor_thread(org, mail, fake_pool):
    loop = asyncio.get_running_loop()
    counting = CountingExecutor(); loop.set_default_executor(counting)
    await run(org, fake_pool)
    assert counting.submitted == 0 and mail


async def test_dispatch_renders_through_the_pool_only(org, mail, fake_pool, monkeypatch):
    monkeypatch.setattr(render, "render_to_file", lambda *a, **k: pytest.fail("rendered in-process"))
    await run(org, fake_pool)
    assert len(fake_pool.calls) == 5


# --- the pool's errors (T4), the run's record and the loop
async def test_a_build_that_fails_marks_that_recipient_failed_and_the_rest_still_go(org, mail, db):
    errors = {1: RenderTimeout("slow"), 2: RenderCrashed("gone"), 3: RuntimeError("boom")}
    pool = FakePool(error=lambda n: errors.get(n))
    assert await run(org, pool) == 1
    assert sorted(m["to"] for m in mail) == ["ann@gmail.test", "noexport@allowed.test"]
    run_row = latest_run(db)
    assert (run_row.status, run_row.sent, run_row.skipped, run_row.failed) == ("sent", 2, 0, 3)
    assert skipped_line(org, mid(org.full)).details["reason"] == "send_failed"
    assert not any(path.exists() for _, path in pool.calls)


async def test_access_changed_in_the_build_skips_that_recipient(org, mail, db):
    pool = FakePool(error=lambda n: render.AccessChanged("narrowed") if n == 1 else None)
    await run(org, pool)
    assert skipped_line(org, mid(org.full)).details["reason"] == "no_access"
    assert len(mail) == 4 and db.get(ReportSchedule, org.schedule.id, populate_existing=True).status == "active"


async def test_a_template_refused_in_the_build_pauses_the_schedule(org, mail, db):
    from backend.services.reports.templates import MissingDepartment

    pool = FakePool(error=lambda n: MissingDepartment() if n == 2 else None)
    await run(org, pool)
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert (s.status, s.paused_reason) == ("paused", "missing_department")
    assert [m["to"] for m in mail] == ["full@allowed.test"] and len(pool.calls) == 2  # nothing more after the pause
    r = latest_run(db)
    assert (r.status, r.reason, r.sent, r.skipped, r.failed) == ("sent", "missing_department", 1, 0, 0)
    assert s.consecutive_failures == 0  # a pause is not a failed run


async def test_a_run_paused_before_anything_went_is_skipped_with_the_pause_code(org, mail, db):
    db.add(ReportScheduleRecipient(tenant_id=org.tenant.id, schedule_id=org.schedule.id,
                                   membership_id=mid(org.owner)))  # the owner's copy is built first
    db.commit()
    pool = FakePool(error=lambda n: render.AccessChanged("owner narrowed") if n == 1 else None)
    await run(org, pool)
    s = db.get(ReportSchedule, org.schedule.id, populate_existing=True)
    assert (s.status, s.paused_reason) == ("paused", "owner_access") and mail == []
    r = latest_run(db)
    assert (r.status, r.reason, r.sent, r.failed) == ("skipped", "owner_access", 0, 0)


async def test_a_stopped_pool_leaves_the_run_for_recovery(org, mail, db):
    pool = FakePool(error=lambda n: PoolStopped("stopping") if n == 2 else None)
    await run(org, pool)
    assert latest_run(db).status == "sending" and len(pool.calls) == 2
    assert not any(path.exists() for _, path in pool.calls)


async def test_no_email_server_fails_the_run(org, mail, fake_pool, db, monkeypatch):
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: None)
    await run(org, fake_pool)
    assert mail == [] and fake_pool.calls == []
    assert (latest_run(db).status, latest_run(db).reason) == ("failed", "no_server")
    assert last_audit(db, "reports.schedule_failed").details["reason"] == "no_server"


async def test_a_send_that_fails_is_a_send_failed_skip_counted_as_failed(org, mail, fake_pool, db, monkeypatch):
    real = email_service.send_email_sync

    def refuse_full(config, to, *args, **kwargs):
        return (False, "SMTP error") if to == "full@allowed.test" else real(config, to, *args, **kwargs)
    monkeypatch.setattr(email_service, "send_email_sync", refuse_full)
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.full)).details["reason"] == "send_failed"
    assert (latest_run(db).sent, latest_run(db).failed) == (4, 1)


async def test_run_record_counts_and_the_sent_line(org, mail, fake_pool, db):
    org.full.memberships[0].is_active = False; db.commit()
    await run(org, fake_pool)
    r = latest_run(db)
    assert (r.status, r.sent, r.skipped, r.failed) == ("sent", 4, 1, 0)
    line = sent_line(org, "billing@allowed.test").details
    assert {k: line[k] for k in ("schedule_id", "template_id", "report", "recipient", "delivery", "format", "rows",
                                 "downgraded", "manual")} == {
        "schedule_id": org.schedule.id, "template_id": org.template.id, "report": "call_detail",
        "recipient": mid(org.billing_only), "delivery": "attachment", "format": "csv", "rows": 1,
        "downgraded": None, "manual": False}
    assert "format" not in sent_line(org, "ann@gmail.test").details  # a link has no format
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.schedule_%"))).all()
    assert lines and not any("@" in json.dumps(l.details) for l in lines)  # ids only: no address in any line


# --- fix round 1: one recipient's error never ends the run, and a send that went is always audited
async def test_an_error_formatting_one_copy_fails_that_recipient_only(org, mail, fake_pool, db, monkeypatch):
    original = schedules.format_report_email

    def broken_first(**kw):
        if not mail and len(fake_pool.calls) == 1:  # full's copy
            raise RuntimeError("database is locked")
        return original(**kw)
    monkeypatch.setattr(schedules, "format_report_email", broken_first)
    await run(org, fake_pool)
    assert sorted(m["to"] for m in mail) == ["ann@gmail.test", "billing@allowed.test", "nocalls@allowed.test",
                                             "noexport@allowed.test"]
    r = latest_run(db)
    assert (r.status, r.sent, r.skipped, r.failed) == ("sent", 4, 0, 1)
    assert skipped_line(org, mid(org.full)).details["reason"] == "send_failed"
    assert not any(path.exists() for _, path in fake_pool.calls)


async def test_an_error_finding_one_recipient_fails_that_recipient_only(org, mail, fake_pool, db, monkeypatch):
    real = schedules.recipient_for

    def locked_for_full(db_, plan, membership_id):
        if membership_id == mid(org.full):
            raise RuntimeError("database is locked")
        return real(db_, plan, membership_id)
    monkeypatch.setattr(schedules, "recipient_for", locked_for_full)
    await run(org, fake_pool)
    assert len(mail) == 4 and (latest_run(db).sent, latest_run(db).failed) == (4, 1)


async def test_a_sent_line_whose_first_commit_fails_is_written_on_the_retry(org, mail, fake_pool, db, monkeypatch):
    real, failed_once = schedules._audit_run, []

    def flaky(db_, plan, action, details):
        if action == "reports.schedule_sent" and not failed_once:
            failed_once.append(True)
            raise RuntimeError("database is locked")
        return real(db_, plan, action, details)
    monkeypatch.setattr(schedules, "_audit_run", flaky)
    await run(org, fake_pool)
    assert failed_once and sent_line(org, "full@allowed.test")       # written on the second try
    assert len(mail) == 5 and (latest_run(db).sent, latest_run(db).failed) == (5, 0)


async def test_a_sent_copy_whose_line_cant_be_written_is_logged_and_still_counted_sent(org, mail, fake_pool, db,
                                                                                       monkeypatch, caplog):
    real = schedules._audit_run

    def never_for_full(db_, plan, action, details):
        if action == "reports.schedule_sent" and details["recipient"] == mid(org.full):
            raise RuntimeError("database is locked")
        return real(db_, plan, action, details)
    monkeypatch.setattr(schedules, "_audit_run", never_for_full)
    await run(org, fake_pool)
    assert len(mail) == 5 and (latest_run(db).sent, latest_run(db).failed) == (5, 0)  # it went: never send_failed
    assert not [l for l in org.db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_skipped"))]
    assert any("audit line couldn't be written" in r.getMessage() for r in caplog.records)


async def test_a_run_that_cant_be_finished_is_logged(org, mail, fake_pool, db, monkeypatch, caplog):
    def locked(*args, **kwargs):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(schedules, "finish_run", locked)
    assert await run(org, fake_pool) == 1 and len(mail) == 5
    assert any("couldn't be finished" in r.getMessage() for r in caplog.records)


async def test_a_run_whose_row_went_meanwhile_sends_nothing_more(org, mail, db, engine):
    from sqlalchemy import delete as sql_delete

    from backend.models import ReportScheduleRun

    def drop_runs(n):
        if n == 1:
            with Session(engine) as other:
                other.execute(sql_delete(ReportScheduleRun)); other.commit()
    pool = FakePool(on_run=drop_runs)
    await run(org, pool)
    assert mail == [] and len(pool.calls) == 1                                 # T14: ends quietly


async def test_nothing_is_claimed_while_the_pool_is_not_running(org, mail, db):
    pool = FakePool(); pool.started = False
    assert await run(org, pool) == 0
    assert db.get(ReportSchedule, org.schedule.id, populate_existing=True).next_run_at == datetime(2026, 11, 24, 4)


async def test_the_link_email_carries_the_pinned_period_and_organisation(org, mail, fake_pool):
    await run(org, fake_pool)
    text = one(mail, "ann@gmail.test")["text"]
    assert (f"/reports/t/{org.template.id}?tenant_id={org.tenant.id}&range=custom&date_from=2026-11-23"
            "&date_to=2026-11-23") in text


def test_lifespan_stops_the_schedules_before_the_pool(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def start() -> bool:
        return True

    class Pool:
        started = stopped = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True
    pool, began, seen = Pool(), threading.Event(), []

    async def work(session_factory, p):
        began.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append((p is pool, pool.stopped))  # cancelled while the pool still ran
            raise

    async def downloads(session_factory, p):
        await asyncio.Event().wait()
    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main, "render_pool", pool)
    monkeypatch.setattr(main.export_jobs, "work", downloads)
    monkeypatch.setattr(main.schedules, "work", work)
    with TestClient(main.create_app()):
        assert began.wait(10)
    assert seen == [(True, False)] and pool.stopped


def test_a_task_that_raises_on_its_way_out_never_skips_the_other_or_the_pool(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def start() -> bool:
        return True

    class Pool:
        started = stopped = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True
    pool, began, ended = Pool(), threading.Event(), []

    async def raising(session_factory, p):
        began.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("database is locked") from None

    async def downloads(session_factory, p):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            ended.append(pool.stopped)
            raise
    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main, "render_pool", pool)
    monkeypatch.setattr(main.export_jobs, "work", downloads)
    monkeypatch.setattr(main.schedules, "work", raising)
    with TestClient(main.create_app()):
        assert began.wait(10)
    assert ended == [False] and pool.stopped


# --- Project 4, Task 7: caller reports follow the same rules for each recipient
def _caller_schedule(org, report_key, recipients, **filters):
    template = make_template(org.db, org.tenant, org.owner, share_departments=["billing"],
                             role_ids=[org.no_calls.memberships[0].role_id], report_key=report_key,
                             filters={"range": "yesterday", **filters}, name="Callers")
    org.schedule.status = "paused"  # only the new one runs
    org.db.commit()
    return make_schedule(org.db, template, org.owner, recipients, at="08:00", delivery="link",
                         next_run_at=datetime(2026, 11, 24, 4))


async def test_recipient_without_calls_view_is_skipped(org, mail, fake_pool, db):
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    _caller_schedule(org, "top_callers", [org.full, org.no_calls])
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.no_calls)).details["reason"] == "no_calls_view"
    assert not [m for m in mail if m["to"] == "nocalls@allowed.test"]
    assert one(mail, "full@allowed.test")
    assert "no_calls_view" in schedules.SKIP_REASONS


async def test_recipients_of_a_caller_report_wait_while_numbers_are_prepared(org, mail, fake_pool, db):
    _caller_schedule(org, "top_callers", [org.full])  # the calls' numbers aren't filled in yet
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.full)).details["reason"] == "preparing"
    assert mail == [] and fake_pool.calls == []
    assert "preparing" in schedules.SKIP_REASONS


async def test_a_caller_history_sent_line_holds_its_caller_ref_and_no_number(org, mail, fake_pool, db):
    from backend.services import caller_data
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    _caller_schedule(org, "caller_history", [org.full], caller_number="+971501234567")
    await run(org, fake_pool)
    line = sent_line(org, "full@allowed.test").details
    assert line["report"] == "caller_history"
    assert line["caller_ref"] == caller_data.caller_ref(org.tenant.id, "+971501234567")
    assert "+971501234567" not in json.dumps(line) and "501234567" not in json.dumps(line)


async def test_an_owner_who_lost_calls_view_pauses_a_caller_schedule(org, mail, fake_pool, db):
    from backend.permissions import Cap
    from tests.report_helpers import numbers_ready
    from tests.test_roles import custom_role

    numbers_ready(db)
    schedule = _caller_schedule(org, "top_callers", [org.full])
    roles.assign(org.owner.memberships[0], custom_role(db, org.tenant, "No calls", Cap.REPORTS_VIEW, Cap.REPORTS_BUILD,
                                                       Cap.REPORTS_SCHEDULE, Cap.REPORTS_SHARE, Cap.REPORTS_EXPORT))
    db.commit()
    await run(org, fake_pool)
    db.refresh(schedule)
    assert (schedule.status, schedule.paused_reason) == ("paused", "owner_access") and mail == []


# --- final review I1: a Caller history template with no readable caller number
def _no_skip_lines(org) -> list:
    return [l for l in org.db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_skipped"))
            if l.details.get("recipient") is not None]


async def test_a_caller_history_schedule_with_no_number_pauses_once(org, mail, fake_pool, db):
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    schedule = _caller_schedule(org, "caller_history", [org.full, org.billing_only])  # no caller_number saved
    await run(org, fake_pool)
    db.refresh(schedule)
    assert (schedule.status, schedule.paused_reason) == ("paused", "unreadable")
    assert _no_skip_lines(org) == [] and mail == [] and fake_pool.calls == []


async def test_a_recipients_refusal_other_than_404_is_not_no_calls_view(org, mail, fake_pool, db, monkeypatch):
    """Only "they can't run this report" is no_calls_view. Any other refusal is the template's, and pauses."""
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    schedule = _caller_schedule(org, "caller_history", [org.full, org.billing_only])
    monkeypatch.setattr(schedules, "_template_problem", lambda db, schedule, scope: None)  # as if it changed mid-run
    await run(org, fake_pool)
    db.refresh(schedule)
    assert (schedule.status, schedule.paused_reason) == ("paused", "unreadable")
    assert [l.details["reason"] for l in _no_skip_lines(org)] == [] and mail == []


# --- Project 5, Task 4: custom templates follow the same rules for each recipient
BY_CALLER = {"columns": [{"field": "started_at"}], "group_by": "caller", "layout": "summary"}
SUMMARIES_ONLY = {"columns": [{"field": "ai_summary"}], "layout": "table"}


def _custom_schedule(org, recipients, definition, **schedule):
    template = make_template(org.db, org.tenant, org.owner, share_departments=["billing"],
                             role_ids=[org.no_calls.memberships[0].role_id], report_key="custom",
                             filters={"range": "yesterday"}, definition=definition, name="Custom")
    org.schedule.status = "paused"  # only the new one runs
    org.db.commit()
    return make_schedule(org.db, template, org.owner, recipients, at="08:00",
                         next_run_at=datetime(2026, 11, 24, 4), **{"delivery": "link", **schedule})


@pytest.mark.parametrize(("definition", "reason"), [(BY_CALLER, "no_calls_view"), (SUMMARIES_ONLY, "no_access")])
async def test_custom_refusal_skips_the_recipient(org, mail, fake_pool, db, definition, reason):
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    _custom_schedule(org, [org.full, org.no_calls], definition)
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.no_calls)).details["reason"] == reason  # skipped; the run goes on
    assert not [m for m in mail if m["to"] == "nocalls@allowed.test"]
    assert one(mail, "full@allowed.test") and latest_run(db).status == "sent"


async def test_a_caller_grouped_custom_schedule_waits_while_numbers_are_prepared(org, mail, fake_pool, db):
    _custom_schedule(org, [org.full], BY_CALLER)  # the calls' numbers aren't filled in yet
    await run(org, fake_pool)
    assert skipped_line(org, mid(org.full)).details["reason"] == "preparing"
    assert mail == [] and fake_pool.calls == []


async def test_masked_sort_template_dispatches(org, mail, inline_pool, db):
    """A template sorted by caller number, sent as an attachment (masked): sent, never paused, newest first."""
    make_call_log(db, org.tenant, department="billing", caller_id="+971500000009", started_at=datetime(2026, 11, 23, 7))
    make_call_log(db, org.tenant, department="billing", caller_id="+971500000001", started_at=datetime(2026, 11, 23, 5))
    schedule = _custom_schedule(org, [org.full], {
        "columns": [{"field": "started_at"}, {"field": "caller_id"}], "sort": "caller_id", "desc": False},
        delivery="attachment", format="csv")
    await run(org, inline_pool)
    db.refresh(schedule)
    assert schedule.status == "active" and latest_run(db).status == "sent"
    [(_name, data)] = one(mail, "full@allowed.test")["files"]
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))[1:]
    times = [r[0] for r in rows if r and r[0][:1].isdigit()]
    assert len(times) == 4 and times == sorted(times, reverse=True)  # newest first, not by number
    assert "+971500000009" not in data.decode("utf-8-sig")
