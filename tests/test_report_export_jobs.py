import asyncio
import inspect
import re
import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.models import MemberRole, ReportExport
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.email_service import SmtpConfig
from backend.services.reports import epoch, export_jobs, exports, templates
from backend.services.reports.render import AccessChanged, RenderOutcome, RenderSpec
from backend.services.reports.worker import PoolStopped, RenderCrashed, RenderTimeout
from backend.services.scheduler import Scheduler
from tests.conftest import PUBLIC_BASE, make_member
from tests.report_helpers import audit_lines as lines, make_export, make_ready_export


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


class FakePool:
    started = True

    def __init__(self, during=None, error=None):
        self.specs, self.during, self.error = [], during, error

    async def run(self, spec, out_path):
        self.specs.append(spec)
        if self.during:
            self.during()
        if self.error:
            raise self.error
        out_path.write_bytes(b"file")
        return RenderOutcome(rows=3, truncated=False)


async def until(condition, seconds=10):
    for _ in range(int(seconds * 100)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


async def test_run_next_builds_the_oldest_waiting_job_and_marks_it_ready(factory, db, tenant, owner):
    first = make_export(db, owner, tenant, created_at=datetime(2026, 11, 1))
    second = make_export(db, owner, tenant, request_hash="2", created_at=datetime(2026, 11, 2))
    pool = FakePool()
    assert await export_jobs.run_next(factory, pool) is True
    db.expire_all()
    assert (first.status, first.rows, first.attempts, first.size_bytes) == ("ready", 3, 1, 4)
    assert first.expires_at == first.finished_at + timedelta(hours=24) and exports.file_path(first).is_file()
    assert pool.specs == [RenderSpec(tenant_id=tenant.id, user_id=owner.id, membership_id=owner.memberships[0].id,
                                     report_key="call_detail", template_id=None, request_json=first.request_json,
                                     fmt="xlsx", row_cap=100_000, epoch=0, mask_forced=False,
                                     fingerprint=first.fingerprint)]
    assert second.status == "pending"
    assert [l.target_id for l in lines(db, "reports.export_ready")] == [first.public_id]


async def test_run_next_holds_no_thread_while_rendering(factory, db, tenant, owner, monkeypatch):
    make_export(db, owner, tenant)
    in_flight, seen, real = [0], [], asyncio.to_thread

    async def counting(fn, *a, **k):
        in_flight[0] += 1
        try:
            return await real(fn, *a, **k)
        finally:
            in_flight[0] -= 1
    monkeypatch.setattr(export_jobs.asyncio, "to_thread", counting)
    await export_jobs.run_next(factory, FakePool(during=lambda: seen.append(in_flight[0])))
    assert seen == [0] and inspect.iscoroutinefunction(export_jobs.run_next)


async def test_an_erase_while_building_throws_the_file_away_and_builds_again(factory, db, tenant, owner):
    job = make_export(db, owner, tenant)

    def erase():
        with factory() as other:
            epoch.bump(other, tenant.id)
            other.commit()
    await export_jobs.run_next(factory, FakePool(during=erase))
    db.expire_all()
    assert (job.status, job.attempts) == ("pending", 0) and list(exports.exports_dir(tenant.id).iterdir()) == []
    await export_jobs.run_next(factory, FakePool())
    db.expire_all()
    assert job.status == "ready" and job.epoch == 1


@pytest.mark.parametrize("change", ["narrowed", "organisation_off", "account_off"])
async def test_a_job_whose_requester_lost_access_fails_before_it_is_built(factory, db, tenant, change):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
    job, pool = make_export(db, lead, tenant), FakePool()
    match change:
        case "narrowed": lead.memberships[0].departments = ["support"]
        case "organisation_off": tenant.is_active = False
        case "account_off": lead.is_active = False
    db.commit()
    await export_jobs.run_next(factory, pool)
    db.expire_all()
    assert (job.status, job.error, pool.specs) == ("failed", "Your access changed before this download was ready.", [])
    assert lines(db, "reports.export_failed")[0].details["reason"] == "access_changed"


async def test_a_failed_render_says_so_in_plain_words(factory, db, tenant, owner):
    for n, (error, words) in enumerate(((ValueError("x"), export_jobs.FAILED_ERROR),
                                        (RenderTimeout(), export_jobs.FAILED_TIMEOUT),
                                        (AccessChanged(), export_jobs.ACCESS_CHANGED_WAITING))):
        job = make_export(db, owner, tenant, request_hash=str(n))
        await export_jobs.run_next(factory, FakePool(error=error))
        db.refresh(job)
        assert (job.status, job.error) == ("failed", words)
    crashed = make_export(db, owner, tenant, request_hash="c")
    await export_jobs.run_next(factory, FakePool(error=RenderCrashed()))
    db.refresh(crashed)
    assert (crashed.status, crashed.attempts) == ("pending", 1)  # retried once
    await export_jobs.run_next(factory, FakePool(error=RenderCrashed()))
    db.refresh(crashed)
    assert (crashed.status, crashed.error) == ("failed", export_jobs.FAILED_RESTART)


async def test_a_template_refusal_fails_the_job_with_its_own_words(factory, db, tenant, owner):
    job = make_export(db, owner, tenant)
    await export_jobs.run_next(factory, FakePool(error=templates.MissingDepartment()))  # Q9: never widened
    db.refresh(job)
    assert (job.status, job.error) == ("failed", templates.MISSING_DEPARTMENT)
    assert lines(db, "reports.export_failed")[0].details["reason"] == "template_refused"


async def test_a_failed_build_leaves_no_part_file(factory, db, tenant, owner):
    job = make_export(db, owner, tenant)

    def half_written():  # as a child killed mid-write leaves it
        with factory() as other:
            name = other.get(ReportExport, job.id).file_name  # the claim names the file
        (exports.exports_dir(tenant.id) / f"{name}.part").write_bytes(b"half")
    await export_jobs.run_next(factory, FakePool(during=half_written, error=RenderCrashed()))
    assert list(exports.exports_dir(tenant.id).iterdir()) == []


async def test_a_pool_stopped_mid_build_leaves_the_job_for_the_restart(factory, db, tenant, owner):
    job = make_export(db, owner, tenant)
    await export_jobs.run_next(factory, FakePool(error=PoolStopped()))
    db.refresh(job)
    assert (job.status, job.error) == ("running", None)
    export_jobs.recover_interrupted(factory)
    db.refresh(job)
    assert job.status == "pending"


def test_a_restart_retries_a_running_job_once_then_fails_it(factory, db, tenant, owner):
    job = make_export(db, owner, tenant, status="running", attempts=1)
    assert export_jobs.recover_interrupted(factory) == 1
    db.refresh(job)
    assert job.status == "pending"
    job.status, job.attempts = "running", 2
    db.commit()
    export_jobs.recover_interrupted(factory)
    db.refresh(job)
    assert (job.status, job.error) == ("failed", "This download stopped when Keevah restarted. Try again.")
    assert lines(db, "reports.export_failed")[0].details["reason"] == "interrupted"


def test_a_restart_removes_the_part_files_a_killed_build_left(factory, db, tenant, owner):
    folder = exports.exports_dir(tenant.id)
    make_export(db, owner, tenant, status="running", attempts=1, file_name="abc.xlsx")
    (folder / "abc.xlsx.part").write_bytes(b"half")
    (folder / "stray.csv.part").write_bytes(b"half")  # no row names it
    kept = make_ready_export(db, owner, tenant)
    export_jobs.recover_interrupted(factory)
    assert sorted(p.name for p in folder.iterdir()) == [kept.file_name]


async def test_work_builds_one_job_at_a_time_and_a_failed_round_never_ends_it(factory, db, tenant, owner,
                                                                           monkeypatch):
    for n in range(3):
        make_export(db, owner, tenant, request_hash=str(n))
    monkeypatch.setattr(export_jobs, "IDLE_SECONDS", 0.01)
    real, rounds = export_jobs.claim_next, [0]

    def flaky(db):
        rounds[0] += 1
        if rounds[0] == 1:
            raise RuntimeError("the database is busy")
        return real(db)
    monkeypatch.setattr(export_jobs, "claim_next", flaky)

    class Counting(FakePool):
        now = most = 0

        async def run(self, spec, out_path):
            self.now += 1
            self.most = max(self.most, self.now)
            await asyncio.sleep(0.01)
            self.now -= 1
            return await super().run(spec, out_path)
    pool = Counting()
    task = asyncio.create_task(export_jobs.work(factory, pool))
    try:
        await until(lambda: len(pool.specs) == 3)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert pool.most == 1 and rounds[0] >= 4


def outbox(monkeypatch, *, tls: bool = True) -> list[tuple]:
    sent = []
    monkeypatch.setattr(export_jobs.email_service, "resolve_smtp_config",
                        lambda db, tenant=None: SmtpConfig("smtp.test", 587, None, None, "no-reply@test", tls))
    monkeypatch.setattr(export_jobs.email_service, "send_email_sync", lambda *args: sent.append(args) or (True, "sent"))
    return sent


async def test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data(factory, db, tenant, owner, monkeypatch):
    sent = outbox(monkeypatch)
    monkeypatch.setattr(settings, "public_base_url", PUBLIC_BASE)
    tenant.name = 'Acme <a href="//evil">x</a>\r\nBcc: x@evil.test'
    db.commit()
    job = make_export(db, owner, tenant, request_json=ReportRequest(
        filters=ReportFilters(caller_number="+15550001111")).model_dump_json())
    await export_jobs.run_next(factory, FakePool())
    db.refresh(job)
    [(config, to, subject, text, html_body)] = sent  # five arguments: no attachments
    assert to == owner.email and "\r" not in subject and "\n" not in subject
    assert subject.endswith("Your Call detail download is ready")
    assert f"{PUBLIC_BASE}/reports#downloads" in text
    assert re.findall(r'href="([^"]+)"', html_body) == [f"{PUBLIC_BASE}/reports#downloads"]
    assert "Acme &lt;a href=" in html_body and '<a href="//evil">' not in html_body  # N2
    for secret in (job.public_id, job.file_name, "+15550001111", "0001111"):
        assert secret not in text and secret not in html_body


async def test_the_ready_email_is_sent_from_its_own_thread(factory, db, tenant, owner, monkeypatch):
    names = []
    monkeypatch.setattr(export_jobs, "notify_ready",
                        lambda db, export_id: names.append(threading.current_thread().name) or True)
    make_export(db, owner, tenant)
    await export_jobs.run_next(factory, FakePool())
    assert len(names) == 1 and names[0].startswith("report-email")  # Q16: never the default pool


async def test_no_ready_email_without_tls(factory, db, tenant, owner, monkeypatch):
    sent = outbox(monkeypatch, tls=False)  # port 587 without STARTTLS
    job = make_export(db, owner, tenant)
    await export_jobs.run_next(factory, FakePool())
    db.refresh(job)
    assert sent == [] and job.status == "ready"  # the list still shows it


@pytest.mark.parametrize("change", ["organisation_off", "membership_off", "export_off"])
def test_no_ready_email_once_access_has_gone(db, tenant, monkeypatch, change):
    sent = outbox(monkeypatch)
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    job = make_ready_export(db, manager, tenant)  # built; access changes before the email
    match change:
        case "organisation_off": tenant.is_active = False
        case "membership_off": manager.memberships[0].is_active = False
        case "export_off": manager.memberships[0].can_export = False
    db.commit()
    assert export_jobs.notify_ready(db, job.id) is False and sent == []


async def test_the_ready_email_has_no_link_without_a_public_address(factory, db, tenant, owner, monkeypatch):
    sent = outbox(monkeypatch)
    monkeypatch.setattr(settings, "public_base_url", None)
    make_export(db, owner, tenant)
    await export_jobs.run_next(factory, FakePool())
    [(_, _, _, text, html_body)] = sent
    assert "href" not in html_body and "Open Reports in Keevah and find it under Downloads." in text


class LifecyclePool:
    def __init__(self):
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


@pytest.mark.parametrize("holds_lock", [True, False])
def test_lifespan_starts_the_pool_and_worker_only_with_the_scheduler_lock(engine, tmp_path, monkeypatch, holds_lock):
    from backend import main  # as tests/test_alerts.py's lifespan test

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def start() -> bool:
        return holds_lock
    worked, pool, began = [], LifecyclePool(), threading.Event()

    async def work(session_factory, p):
        worked.append(p)
        began.set()
    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main, "render_pool", pool)
    monkeypatch.setattr(main.export_jobs, "work", work)
    with TestClient(main.create_app()):
        if holds_lock:
            assert began.wait(10)  # Q16: wait for the worker to begin, never race the shutdown
    assert (pool.started, worked == [pool], pool.stopped) == (holds_lock, holds_lock, True)


# --- fix round 1
async def test_a_job_left_running_by_a_failed_round_is_failed_and_frees_its_slot(factory, db, tenant, owner,
                                                                                 monkeypatch):
    stuck, after = make_export(db, owner, tenant), make_export(db, owner, tenant, request_hash="after")
    real = export_jobs.finish

    def locked(*args):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(export_jobs, "finish", locked)
    with pytest.raises(RuntimeError):
        await export_jobs.run_next(factory, FakePool())
    db.refresh(stuck)
    left = exports.file_path(stuck)
    assert stuck.status == "running" and left.is_file()
    monkeypatch.setattr(export_jobs, "finish", real)
    await export_jobs.run_next(factory, FakePool())  # the only loop is about to claim: nothing may be running
    db.refresh(stuck), db.refresh(after)
    assert (stuck.status, stuck.error, after.status) == ("failed", export_jobs.FAILED_ERROR, "ready")
    assert not left.exists()
    assert [l.details["reason"] for l in lines(db, "reports.export_failed")] == ["error"]


async def test_the_failed_audit_line_names_the_report_format_and_rows(factory, db, tenant, owner):
    make_export(db, owner, tenant, counted_rows=7, membership_id=None)  # access changed: another membership
    await export_jobs.run_next(factory, FakePool())
    assert lines(db, "reports.export_failed")[0].details == {
        "report": "call_detail", "format": "xlsx", "rows": 7, "reason": "access_changed"}


def test_a_job_failed_between_the_look_and_the_claim_stays_failed(factory, db, tenant, owner, monkeypatch):
    job = make_export(db, owner, tenant)
    real = export_jobs.load_scope

    def meanwhile(db_, **kw):  # as deleting its template (Task 9) fails it, from another session
        with factory() as other:
            other.get(ReportExport, job.id).status = "failed"
            other.commit()
        return real(db_, **kw)
    monkeypatch.setattr(export_jobs, "load_scope", meanwhile)
    with factory() as session:
        assert export_jobs.claim_next(session) is None
    db.refresh(job)
    assert (job.status, job.attempts) == ("failed", 0)


def test_a_start_up_sweep_that_cannot_read_the_folder_never_stops_the_start(factory, tenant, monkeypatch):
    exports.exports_dir(tenant.id)

    def unreadable(self, *a):
        raise PermissionError("denied")
    monkeypatch.setattr(type(exports.exports_root()), "glob", unreadable)
    assert export_jobs.recover_interrupted(factory) == 0


def test_the_app_starts_and_stops_the_pool_when_recovery_fails(engine, tmp_path, monkeypatch):
    from backend import main

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def start() -> bool:
        return True

    async def work(session_factory, p):
        return None

    def broken(session_factory):
        raise RuntimeError("database is locked")
    pool = LifecyclePool()
    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main, "render_pool", pool)
    monkeypatch.setattr(main.export_jobs, "recover_interrupted", broken)
    monkeypatch.setattr(main.export_jobs, "work", work)
    with TestClient(main.create_app()):
        pass
    assert (pool.started, pool.stopped) == (True, True)


def test_shutdown_ends_the_downloads_before_the_scheduler_lets_go_of_its_lock(engine, tmp_path, monkeypatch):
    """M4: another process may take the lock the moment it is released, so the worker and the pool end first; and a
    scheduler that fails to stop never leaves the pool running."""
    from backend import main

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")
    pool, began, seen = LifecyclePool(), threading.Event(), {}

    async def start() -> bool:
        return True

    async def work(session_factory, p):
        began.set()
        await asyncio.Event().wait()  # a worker waiting for its next job: only a cancel ends it

    async def stop():
        seen["pool_stopped"] = pool.stopped
        raise RuntimeError("couldn't release the lock")
    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(sched, "stop", stop)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main, "render_pool", pool)
    monkeypatch.setattr(main.export_jobs, "work", work)
    with pytest.raises(RuntimeError, match="release the lock"):
        with TestClient(main.create_app()):
            assert began.wait(10)
    assert seen == {"pool_stopped": True} and pool.stopped


async def test_the_ready_line_of_a_caller_history_holds_its_caller_ref(factory, db, tenant, owner):
    job = make_export(db, owner, tenant, report_key="caller_history")
    other = make_export(db, owner, tenant, request_hash="2", created_at=datetime(2026, 11, 2))

    class RefPool(FakePool):
        async def run(self, spec, out_path):
            await super().run(spec, out_path)
            return RenderOutcome(rows=3, truncated=False, caller_ref="ref-1" if spec.report_key == "caller_history"
                                 else None)

    pool = RefPool()
    assert await export_jobs.run_next(factory, pool) is True
    assert await export_jobs.run_next(factory, pool) is True
    ready = {l.target_id: l.details for l in lines(db, "reports.export_ready")}
    assert ready[job.public_id]["caller_ref"] == "ref-1" and "caller_ref" not in ready[other.public_id]
