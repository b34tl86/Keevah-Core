"""Nothing outlives an erase, retention, a member or a day (#49, Task 9): download jobs and their files go whenever
the data or the person behind them goes, and every template delete path ends that template's waiting jobs."""
import os
import time
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.database import utcnow
from backend.models import MemberRole, ReportExport, Tenant
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import caller_data, memberships, org_erasure, retention
from backend.services.reports import epoch, export_jobs, exports, templates
from backend.services.reports.filters import mask_number
from tests.conftest import authenticate, make_call_log, make_member
from tests.test_report_export_jobs import FakePool
from tests.report_helpers import audit_lines, make_export, make_ready_export, make_template, manager_role, scope_for
from tests.test_reports_router import CSRF


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_the_sweep_runs_hourly(factory):
    [job] = export_jobs.jobs(factory)
    assert (job.name, job.every) == ("report-exports-sweep", timedelta(hours=1))


def test_the_hourly_sweep_expires_old_files_and_forgets_old_rows(factory, db, tenant, owner):
    lapsed = make_ready_export(db, owner, tenant, expires_at=utcnow() - timedelta(minutes=1))
    fresh = make_ready_export(db, owner, tenant, request_hash="f")
    ancient = make_export(db, owner, tenant, status="failed", request_hash="a",
                          created_at=utcnow() - timedelta(days=8))
    ancient_id = ancient.id
    folder = exports.exports_dir(tenant.id)
    orphan, new_orphan = folder / "orphan.xlsx", folder / "new.xlsx.part"
    orphan.write_bytes(b"x")
    new_orphan.write_bytes(b"x")
    os.utime(orphan, (time.time() - 7200,) * 2)
    gone_org = exports.exports_dir(9999)  # no such organisation
    (gone_org / "a.csv").write_bytes(b"x")
    export_jobs.sweep(factory)
    db.expire_all()
    assert lapsed.status == "expired" and not exports.file_path(lapsed).exists()
    assert fresh.status == "ready" and exports.file_path(fresh).exists()
    assert db.get(ReportExport, ancient_id) is None
    assert not orphan.exists() and new_orphan.exists() and not gone_org.exists()
    assert [(line.target_id, line.details["reason"]) for line in audit_lines(db, "reports.export_expired")] == [
        (lapsed.public_id, "time")]


def test_the_sweep_ends_jobs_left_waiting_or_running_past_the_keep_time(factory, db, tenant, owner):
    """After a backup restore, old jobs must not build and email people: past KEEP_ROWS they fail and go (M7)."""
    old = utcnow() - export_jobs.KEEP_ROWS - timedelta(minutes=1)
    waiting = make_export(db, owner, tenant, request_hash="w", created_at=old)
    running = make_export(db, owner, tenant, status="running", request_hash="r", created_at=old,
                          file_name="c" * 32 + ".xlsx")
    exports.file_path(running).with_name(running.file_name + ".part").write_bytes(b"x")
    recent = make_export(db, owner, tenant, request_hash="n")
    ids, public_ids = (waiting.id, running.id), (waiting.public_id, running.public_id)
    export_jobs.sweep(factory)
    db.expire_all()
    assert all(db.get(ReportExport, i) is None for i in ids) and recent.status == "pending"
    assert sorted((line.target_id, line.details["reason"]) for line in audit_lines(db, "reports.export_failed")) == \
        sorted((p, "interrupted") for p in public_ids)
    assert not (exports.exports_dir(tenant.id) / ("c" * 32 + ".xlsx.part")).exists()


def test_the_sweep_keeps_a_running_jobs_part_file(factory, db, tenant, owner):
    running = make_export(db, owner, tenant, status="running", file_name="b" * 32 + ".xlsx")
    part = exports.exports_dir(tenant.id) / (running.file_name + ".part")
    part.write_bytes(b"x")
    os.utime(part, (time.time() - 7200,) * 2)
    export_jobs.sweep(factory)
    assert part.exists()


def test_the_sweep_tolerates_a_file_it_cannot_delete_yet(factory, db, tenant, owner, monkeypatch):
    job = make_ready_export(db, owner, tenant, expires_at=utcnow() - timedelta(minutes=1))
    held, real = exports.file_path(job), os.unlink

    def unlink(path, *args, **kwargs):  # Windows: a file still being downloaded can't be deleted
        if Path(path) == held:
            raise PermissionError(13, "in use")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    export_jobs.sweep(factory)  # no exception
    db.expire_all()
    assert job.status == "expired" and held.exists()
    monkeypatch.setattr(os, "unlink", real)
    os.utime(held, (time.time() - 7200,) * 2)
    export_jobs.sweep(factory)
    assert not held.exists()  # an orphan now: gone on the next run


def test_clear_history_deletes_downloads_and_their_files(db, tenant, owner, super_admin):
    job = make_ready_export(db, owner, tenant)
    erased = org_erasure.clear_history(db, tenant, super_admin)
    assert erased["report_downloads"] == 1
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
    assert not exports.file_path(job).exists() and epoch.current(db, tenant.id) == 1


def test_removing_an_organisation_deletes_its_download_folder(db, tenant, owner, super_admin):
    make_ready_export(db, owner, tenant)
    folder = exports.exports_dir(tenant.id)
    tenant.is_active = False
    db.commit()
    org_erasure.remove(db, tenant, super_admin)
    assert not folder.exists()


def _erase(db, tenant, number="+15550001111") -> dict:
    caller = caller_data.find_caller(db, tenant, number)
    erased = caller_data.erase(caller)
    db.commit()
    for step in caller.after_commit:
        step()
    db.expire_all()
    return erased


def test_a_caller_erase_ends_ready_downloads_and_jobs_naming_the_number(app, db, tenant, owner):
    make_call_log(db, tenant, caller_id="+15550001111")
    done = make_ready_export(db, owner, tenant)
    naming = make_export(db, owner, tenant, request_hash="n", request_json=ReportRequest(
        filters=ReportFilters(caller_number="+1 555 000 1111")).model_dump_json())
    other = make_export(db, owner, tenant, request_hash="o")
    _erase(db, tenant)
    assert done.status == "expired" and not exports.file_path(done).exists()
    assert db.get(ReportExport, naming.id) is None and other.status == "pending"
    assert epoch.current(db, tenant.id) == 1
    assert [line.details["reason"] for line in audit_lines(db, "reports.export_expired")] == ["erased"]
    r = authenticate(TestClient(app), owner).get(f"/api/reports/exports/{done.public_id}/download")
    assert r.status_code == 410


def test_a_caller_erase_counts_and_deletes_every_download_naming_the_caller(db, tenant, owner):
    """The same rule as templates (Q6): exact numbers however written, and prefixes of 6+ digits; plus a job on a
    template that names the caller, whose stored number another person's job masks (it is found by its template)."""
    def job(tag, **filters):
        return make_export(db, owner, tenant, request_hash=tag, request_json=ReportRequest(
            filters=ReportFilters(**filters)).model_dump_json())

    ready = make_ready_export(db, owner, tenant, request_hash="r", request_json=ReportRequest(
        filters=ReportFilters(caller_number="+15550001111")).model_dump_json())
    prefix = job("p", caller_number="+1555000111", caller_match="starts_with")
    broad = job("b", caller_number="+1555", caller_match="starts_with")
    someone_else = job("s", caller_number="+15550009999")
    template = make_template(db, owner, tenant, filters={"caller_number": "+15550001111"},
                             role_ids=[manager_role(db)])
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    # As request_export stores it for someone else's template: the number masked (templates.filters_for)
    shown = ReportFilters(caller_number=mask_number("+15550001111"))
    assert shown.caller_number != "+15550001111" and not caller_data.find_caller(db, tenant, "+15550001111").is_theirs(
        shown.caller_number)
    masked = make_export(db, manager, tenant, request_hash="t", template_id=template.id,
                         request_json=ReportRequest(filters=shown).model_dump_json())
    caller = caller_data.find_caller(db, tenant, "+15550001111")
    assert caller_data.counts(caller_data.search(caller))["report_downloads"] == 3
    erased = _erase(db, tenant)
    assert erased["report_downloads"] == 3
    for gone in (ready, prefix, masked):
        assert db.get(ReportExport, gone.id) is None
    assert not exports.file_path(ready).exists()
    assert db.get(ReportExport, broad.id) is not None and db.get(ReportExport, someone_else.id) is not None


def test_a_caller_erase_writes_no_ended_lines_for_the_downloads_it_deletes(db, tenant, owner):
    """A download naming the caller is deleted: it is not also expired, or failed with its template (M3)."""
    ready = make_ready_export(db, owner, tenant, request_hash="r", request_json=ReportRequest(
        filters=ReportFilters(caller_number="+15550001111")).model_dump_json())
    template = make_template(db, owner, tenant, filters={"caller_number": "+15550001111"})
    waiting = make_export(db, owner, tenant, request_hash="w", template_id=template.id)
    kept = make_ready_export(db, owner, tenant, request_hash="k")
    db.autoflush = False  # as the app's SessionLocal: the erase's deletes are still pending when expire_ready reads
    _erase(db, tenant)
    assert db.get(ReportExport, ready.id) is None and db.get(ReportExport, waiting.id) is None
    assert [line.target_id for line in audit_lines(db, "reports.export_expired")] == [kept.public_id]
    assert audit_lines(db, "reports.export_failed") == []


def test_retention_ends_downloads_that_reach_past_the_cut_off(app, db, tenant, owner):
    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=utcnow() - timedelta(days=40))
    reaching = make_ready_export(db, owner, tenant, period_start=utcnow() - timedelta(days=40))
    reaching_file = exports.file_path(reaching)
    recent = make_ready_export(db, owner, tenant, request_hash="r", period_start=utcnow() - timedelta(days=10))
    retention.purge_expired(db)
    db.expire_all()
    assert reaching.status == "expired" and not reaching_file.exists()
    assert [line.details["reason"] for line in audit_lines(db, "reports.export_expired")] == ["retention"]
    # The hourly purge leaves the epoch alone: a download within the period still downloads
    assert recent.status == "ready" and epoch.current(db, tenant.id) == 0
    r = authenticate(TestClient(app), owner).get(f"/api/reports/exports/{recent.public_id}/download")
    assert r.status_code == 200


async def test_a_build_covering_days_a_purge_deleted_meanwhile_is_never_marked_ready(factory, db, tenant, owner):
    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=utcnow() - timedelta(days=15))  # read by the build, then purged
    job = make_export(db, owner, tenant, period_start=utcnow() - timedelta(days=20))

    def purge():  # the hourly purge, with a shorter period set while the file is being built
        with factory() as other:
            other.get(Tenant, tenant.id).retention_days = 10
            other.commit()
            assert retention.purge_expired(other) == {tenant.id: 1}
    await export_jobs.run_next(factory, FakePool(during=purge))
    db.expire_all()
    # Refused like a build an erase overtook: the file goes and the job waits to be built again (no attempt used)
    assert (job.status, job.attempts, job.file_name) == ("pending", 0, None)
    assert [f.name for f in exports.exports_dir(tenant.id).iterdir()] == []
    assert epoch.current(db, tenant.id) == 0  # only this job was spoiled, not the organisation's epoch
    assert audit_lines(db, "reports.export_ready") == []
    await export_jobs.run_next(factory, FakePool())  # built after the purge: only what is left
    db.expire_all()
    assert job.status == "ready" and exports.file_path(job).is_file()


def test_the_sweep_goes_on_past_a_file_that_vanished(factory, db, tenant, monkeypatch):
    folder = exports.exports_dir(tenant.id)
    vanished, orphan = folder / "a.xlsx", folder / "b.xlsx"
    for path in (vanished, orphan):
        path.write_bytes(b"x")
        os.utime(path, (time.time() - 7200,) * 2)
    real = Path.lstat

    def lstat(self, *args, **kwargs):  # deleted by someone else between the listing and the look
        if self == vanished:
            raise FileNotFoundError(2, "gone")
        return real(self, *args, **kwargs)
    monkeypatch.setattr(Path, "lstat", lstat)
    export_jobs.sweep(factory)
    assert not orphan.exists()


def test_removing_a_member_deletes_their_downloads_and_files(db, tenant, owner):
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    file = exports.file_path(make_ready_export(db, manager, tenant))
    memberships.remove_member(db, scope_for(db, owner, tenant), manager.memberships[0])
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0 and not file.exists()


def test_deleting_an_account_deletes_its_download_files_at_once(super_admin_client, db, tenant):
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    file = exports.file_path(make_ready_export(db, boss, tenant))
    assert super_admin_client.delete(f"/api/users/{boss.id}/permanent", headers=CSRF).status_code == 204
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0 and not file.exists()


# --- a deleted template's id may be reused: its waiting jobs fail, so none can build a newer template
def _shared_template_jobs(db, tenant, owner):
    """A template `owner` shares with managers; a manager's waiting job on it and a finished one."""
    template = make_template(db, owner, tenant, filters={"caller_number": "+15550001111"},
                             role_ids=[manager_role(db)])
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    waiting = make_export(db, manager, tenant, request_hash="w", template_id=template.id)
    built = make_ready_export(db, manager, tenant, request_hash="b", template_id=template.id)
    return template, waiting, built


def _ended(db, waiting, built) -> None:
    db.expire_all()
    assert (waiting.status, waiting.file_name, waiting.error) == ("failed", None, exports.TEMPLATE_DELETED)
    assert built.status == "ready"  # a finished file was built from the template as it was
    [line] = audit_lines(db, "reports.export_failed")
    assert (line.target_id, line.details["reason"]) == (waiting.public_id, "template_deleted")


def test_deleting_a_template_fails_its_waiting_downloads(owner_client, db, tenant, owner):
    template, waiting, built = _shared_template_jobs(db, tenant, owner)
    assert owner_client.delete(f"/api/reports/templates/{template.id}", headers=CSRF).status_code == 204
    _ended(db, waiting, built)


def test_removing_a_templates_owner_fails_its_waiting_downloads(owner_client, db, tenant, owner):
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    _template, waiting, built = _shared_template_jobs(db, tenant, boss)
    assert owner_client.delete(f"/api/tenants/{tenant.id}/members/{boss.id}", headers=CSRF).status_code < 300
    _ended(db, waiting, built)


def test_deleting_a_templates_owner_account_fails_its_waiting_downloads(super_admin_client, db, tenant):
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    _template, waiting, built = _shared_template_jobs(db, tenant, boss)
    assert super_admin_client.delete(f"/api/users/{boss.id}/permanent", headers=CSRF).status_code == 204
    _ended(db, waiting, built)


def test_clear_historys_template_removal_fails_its_waiting_downloads(db, tenant, owner):
    _template, waiting, built = _shared_template_jobs(db, tenant, owner)
    assert templates.remove_with_caller_numbers(db, tenant.id) == 1
    db.commit()
    _ended(db, waiting, built)


def test_a_purge_spoils_only_running_builds_that_reach_past_the_cut_off(db, tenant, owner):
    reaching = make_export(db, owner, tenant, status="running", epoch=0, period_start=utcnow() - timedelta(days=40))
    kept = make_export(db, owner, tenant, request_hash="k", status="running", period_start=utcnow() - timedelta(days=5))
    assert exports.rebuild_reaching(db, tenant.id, started_before=utcnow() - timedelta(days=30)) == 1
    db.commit()
    db.expire_all()
    assert (reaching.epoch, kept.epoch) == (exports.SPOILED_EPOCH, 0)


def test_a_build_finishing_inside_the_purge_is_never_left_ready(factory, db, tenant, owner, monkeypatch):
    """The purge's two steps with a build finishing between them: whichever comes first, no ready file holds purged
    calls (rebuild_reaching opens the write transaction before expire_ready reads)."""
    from backend.services.reports.render import RenderOutcome

    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=utcnow() - timedelta(days=40))
    job = make_export(db, owner, tenant, period_start=utcnow() - timedelta(days=40))
    with factory() as worker:
        claimed = export_jobs.claim_next(worker)
    claimed.out_path.write_bytes(b"file")
    real = exports.expire_ready

    def expire_then_finish(*args, **kwargs):
        paths = real(*args, **kwargs)
        with factory() as worker:  # the build finishes right after the purge looked for ready files
            export_jobs.finish(worker, claimed, RenderOutcome(rows=3, truncated=False))
        return paths
    monkeypatch.setattr(exports, "expire_ready", expire_then_finish)
    retention.purge_expired(db)
    db.expire_all()
    assert job.status != "ready" and not claimed.out_path.exists()
