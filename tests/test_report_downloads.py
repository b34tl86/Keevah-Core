import json
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from limits import parse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.database import Base, get_engine, utcnow
from backend.middleware import rate_limit
from backend.models import MemberRole, ReportExport, Tenant, User, UserRole
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports import exports, render
from tests.conftest import add_membership, authenticate, make_call_log, make_member, make_tenant, make_user
from tests.report_helpers import audit_lines, freeze, make_export, make_ready_export, make_template, scope_for

CSRF = {"X-CSRF-Token": "test-csrf-token"}
DAY = {"range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20"}


@pytest.fixture
def calls(db, tenant):
    return [make_call_log(db, tenant, caller_id=f"+1555000{n:04}") for n in range(3)]  # 20 Oct 2026, 09:30


@pytest.fixture
def small(monkeypatch):  # 2 rows or more go to the background
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 2)
    monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 2)


def ask(client, key="call_detail", fmt="xlsx", filters=DAY, query=""):
    return client.post(f"/api/reports/{key}/export{query}", json={"filters": filters, "format": fmt}, headers=CSRF)


lines = audit_lines
ready = make_ready_export


def test_a_small_download_is_still_a_file(owner_client, db, calls, monkeypatch):
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 4)
    r = ask(owner_client, fmt="csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0 and len(lines(db, "reports.exported")) == 1


def test_a_large_download_becomes_a_background_job(owner_client, db, tenant, owner, calls, small):
    r = ask(owner_client, filters={**DAY, "caller_number": "+1555000", "caller_match": "starts_with"})
    assert r.status_code == 202
    body = r.json()
    assert (body["status"], body["rows"], body["report"], body["title"], body["format"]) == \
        ("preparing", 3, "call_detail", "Call detail", "xlsx")
    job = db.scalar(select(ReportExport))
    assert (job.public_id, job.tenant_id, job.user_id, job.membership_id, job.status, job.counted_rows) == (
        body["id"], tenant.id, owner.id, owner.memberships[0].id, "pending", 3)
    assert job.fingerprint == exports.scope_fingerprint(scope_for(db, owner, tenant))
    [line] = lines(db, "reports.export_requested")
    assert (line.target_type, line.target_id, line.details["report"], line.details["format"], line.details["rows"]) == \
        ("report_export", body["id"], "call_detail", "xlsx", 3)
    assert "+1555000" not in json.dumps(line.details)  # INJ-9: the filters go through audit_filters
    assert lines(db, "reports.exported") == []


def test_a_large_template_download_becomes_a_background_job(owner_client, db, tenant, owner, calls, small):
    template = make_template(db, owner, tenant, filters=ReportFilters(**DAY).model_dump(mode="json"))
    r = owner_client.post(f"/api/reports/templates/{template.id}/export", json={"format": "csv"}, headers=CSRF)
    assert r.status_code == 202 and r.json()["status"] == "preparing"
    job = db.scalar(select(ReportExport))
    assert (job.template_id, job.report_key, job.tenant_id, job.user_id) == (
        template.id, "call_detail", tenant.id, owner.id)
    [line] = lines(db, "reports.export_requested")
    assert line.details["template"] == template.id and line.target_id == job.public_id
    assert lines(db, "reports.exported") == []  # nothing was built in the request


def test_a_background_job_keeps_the_dates_it_was_asked_for(owner_client, db, tenant, small, monkeypatch):
    freeze(monkeypatch)  # Tue 24 Nov 2026 08:00 UTC
    for minute in range(3):
        make_call_log(db, tenant, started_at=datetime(2026, 11, 24, 7, minute))
    assert ask(owner_client, filters={"range": "today"}).status_code == 202
    saved = ReportRequest.model_validate_json(db.scalar(select(ReportExport)).request_json)
    assert (saved.filters.range, saved.filters.date_from, saved.filters.date_to, saved.filters.tenant_id) == \
        ("custom", date(2026, 11, 24), date(2026, 11, 24), tenant.id)
    assert db.scalar(select(ReportExport.period_start)) == datetime(2026, 11, 24)


def test_the_same_request_while_it_is_prepared_reuses_the_job(owner_client, db, calls, small):
    first, again = ask(owner_client).json(), ask(owner_client).json()
    assert first["id"] == again["id"] and len(lines(db, "reports.export_requested")) == 1
    assert ask(owner_client, fmt="csv").json()["id"] != first["id"]  # another format is another job


def test_download_caps_per_person_organisation_and_server(app, db, tenant, owner, calls, small, monkeypatch):
    client = authenticate(TestClient(app), owner)
    assert ask(client, fmt="xlsx").status_code == ask(client, fmt="csv").status_code == 202
    r = ask(client, fmt="pdf")
    assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_YOURS)
    db.execute(update(ReportExport).values(status="ready"))
    db.commit()  # finished ones don't count
    for n in range(5):
        make_export(db, make_member(db, tenant, f"m{n}@test.com", MemberRole.manager), tenant)
    r = ask(client, fmt="pdf")
    assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_HERE)
    db.execute(update(ReportExport).values(status="failed"))
    db.commit()
    monkeypatch.setattr(exports, "MAX_ON_SERVER", 1)
    bluebay = make_tenant(db, "Bluebay", "bluebay")
    make_export(db, make_member(db, bluebay, "b@bluebay.test", MemberRole.manager), bluebay)
    r = ask(client, fmt="pdf")
    assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_SERVER)


def test_two_requests_at_once_cannot_pass_a_cap_together(tmp_path, monkeypatch):
    # A file database, a session per thread: the in-memory test engine shares one connection.
    engine = get_engine(f"sqlite:///{tmp_path / 'race.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        tenant = make_tenant(setup)
        owner = make_member(setup, tenant, "o@test.com", MemberRole.owner)
        ids = (tenant.id, owner.id)
    monkeypatch.setattr(exports, "MAX_PER_PERSON", 1)
    real_count = exports._active_counts  # the cap count, slowed so both requests would pass it unlocked

    def slow_count(*args, **kwargs):
        counts = real_count(*args, **kwargs)
        time.sleep(0.3)
        return counts
    monkeypatch.setattr(exports, "_active_counts", slow_count)
    answers = []

    def ask_for(fmt):
        with Session(engine) as db:
            scope = scope_for(db, db.get(User, ids[1]), db.get(Tenant, ids[0]))
            ctx = render.report_context(db, scope, for_export=True)
            try:
                exports.request_export(db, scope, "call_detail", ReportRequest(), ctx, fmt, 5_000, request=None)
                answers.append(202)
            except HTTPException as e:
                answers.append(e.status_code)
    threads = [threading.Thread(target=ask_for, args=(fmt,)) for fmt in ("csv", "xlsx")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [202, 429]
    engine.dispose()


def test_all_organisations_view_downloads_up_to_5000_rows_only(super_admin_client, db, tenant, calls, monkeypatch):
    monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 3)
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
    assert ask(super_admin_client, fmt="csv").status_code == 200  # 3 rows: at the cap, a file
    make_call_log(db, tenant)
    r = ask(super_admin_client, fmt="csv")
    assert (r.status_code, r.json()["detail"]) == (422, "Choose one organisation for downloads over 5,000 rows")
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0


@pytest.mark.parametrize("key", ["department_summary", "put_through"])
def test_the_all_organisations_cap_on_a_summary_report_counts_calls(super_admin_client, db, tenant, calls,
                                                                    monkeypatch, key):
    """A report with no long table is capped by the calls it reads (M5), so the message says calls, not rows."""
    monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 3)
    make_call_log(db, tenant)
    r = ask(super_admin_client, key=key, fmt="csv")
    assert (r.status_code, r.json()["detail"]) == (422, "Choose one organisation for downloads over 5,000 calls")


def test_an_operator_on_one_organisation_gets_a_job_of_their_own(super_admin_client, db, tenant, super_admin, calls,
                                                                 small):
    assert ask(super_admin_client, query=f"?tenant_id={tenant.id}").status_code == 202
    job = db.scalar(select(ReportExport))
    assert (job.user_id, job.membership_id, job.tenant_id) == (super_admin.id, None, tenant.id)


# --- the Downloads list and fetching a prepared file
def fetch(client, job):
    return client.get(f"/api/reports/exports/{job.public_id}/download")


def test_the_downloads_list_shows_only_your_own_in_this_organisation(owner_client, db, tenant, owner):
    bluebay = make_tenant(db, "Bluebay", "bluebay")
    add_membership(db, owner, bluebay, MemberRole.owner)
    waiting = make_export(db, owner, tenant, created_at=datetime(2026, 10, 20, 9, 0))
    done = ready(db, owner, tenant, request_hash="b")
    old = make_export(db, owner, tenant, status="ready", request_hash="c", expires_at=utcnow() - timedelta(minutes=1),
                      created_at=datetime(2026, 10, 19, 9, 0))
    make_export(db, make_member(db, tenant, "c@test.com", MemberRole.manager), tenant)  # a colleague's
    make_export(db, owner, bluebay)  # their own, in another organisation
    body = owner_client.get(f"/api/reports/exports?tenant_id={tenant.id}").json()
    assert [(e["id"], e["status"]) for e in body] == [
        (done.public_id, "ready"), (waiting.public_id, "preparing"), (old.public_id, "expired")]


def test_the_downloads_list_is_the_newest_twenty(owner_client, db, tenant, owner):
    for n in range(22):
        make_export(db, owner, tenant, request_hash=str(n), created_at=datetime(2026, 10, 1) + timedelta(hours=n))
    assert len(owner_client.get("/api/reports/exports").json()) == 20


def test_one_operator_never_lists_anothers_downloads(app, db, tenant, super_admin):
    make_export(db, super_admin, tenant)  # membership_id None, like every operator's
    first = authenticate(TestClient(app), super_admin)
    second = authenticate(TestClient(app), make_user(db, "op2@example.com", UserRole.super_admin))
    assert len(first.get(f"/api/reports/exports?tenant_id={tenant.id}").json()) == 1
    assert second.get(f"/api/reports/exports?tenant_id={tenant.id}").json() == []  # EX-16


def test_polling_downloads_skips_the_shared_address_limit(owner_client, monkeypatch):
    monkeypatch.setattr(rate_limit, "_default", parse("3/minute"))
    for _ in range(6):
        assert owner_client.get("/api/reports/exports").status_code == 200
    assert owner_client.get("/api/reports").status_code == 200  # the address's 3 are untouched


def test_anonymous_polling_is_still_limited_per_address(app, monkeypatch):
    monkeypatch.setattr(rate_limit, "_poll_address", parse("3/minute"))
    anonymous = TestClient(app)
    assert [anonymous.get("/api/reports/exports").status_code for _ in range(4)] == [401, 401, 401, 429]


def test_downloads_list_has_its_own_limit_per_person(app, owner, manager):
    mine, theirs = authenticate(TestClient(app), owner), authenticate(TestClient(app), manager)
    assert all(mine.get("/api/reports/exports").status_code == 200 for _ in range(60))
    assert mine.get("/api/reports/exports").status_code == 429
    assert theirs.get("/api/reports/exports").status_code == 200  # same address, another person


def test_a_ready_download_is_streamed_from_disk_and_audited(owner_client, db, tenant, owner, monkeypatch):
    job = ready(db, owner, tenant, created_at=datetime(2026, 10, 20, 9, 30))
    from backend.routers import reports as router

    served = []

    class Spy(router.FileResponse):  # the file goes out as a streamed FileResponse, never read into memory
        def __init__(self, path, *args, **kwargs):
            served.append(Path(path))
            super().__init__(path, *args, **kwargs)

    monkeypatch.setattr(router, "FileResponse", Spy)
    r = fetch(owner_client, job)
    assert served == [exports.file_path(job)]
    assert r.status_code == 200 and r.content == b"PK\x03\x04 a workbook"
    assert r.headers["content-disposition"] == 'attachment; filename="call-detail-20261020-093000.xlsx"'
    assert r.headers["cache-control"] == "private, no-store" and r.headers["x-content-type-options"] == "nosniff"
    [line] = lines(db, "reports.export_downloaded")
    assert (line.target_id, line.details) == (job.public_id, {"report": "call_detail", "format": "xlsx", "rows": 3})


def test_download_answers_404_to_anyone_else(app, db, tenant, owner, super_admin):
    job = ready(db, owner, tenant)
    colleague = authenticate(TestClient(app), make_member(db, tenant, "c@test.com", MemberRole.manager))
    operator = authenticate(TestClient(app), super_admin)
    assert fetch(colleague, job).status_code == 404
    assert operator.get(f"/api/reports/exports/{job.public_id}/download?tenant_id={tenant.id}").status_code == 404
    assert fetch(authenticate(TestClient(app), owner), job).status_code == 200


def test_download_answers_410_once_access_has_changed(app, db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
    job, client = ready(db, lead, tenant), authenticate(TestClient(app), lead)
    lead.memberships[0].departments = ["support", "billing"]
    db.commit()
    assert fetch(client, job).status_code == 200  # the same departments in another order
    lead.memberships[0].departments = ["support"]
    db.commit()
    r = fetch(client, job)
    assert (r.status_code, r.json()["detail"]) == (410, "Your access has changed since this download was prepared")


def test_download_answers_410_after_an_erase_since_it_was_built(owner_client, db, tenant, owner):
    from backend.services.reports import epoch

    job = ready(db, owner, tenant, epoch=epoch.current(db, tenant.id))
    epoch.bump(db, tenant.id)
    db.commit()
    r = fetch(owner_client, job)
    assert (r.status_code, r.json()["detail"]) == (410, exports.EXPIRED_MESSAGE)


def test_an_operators_download_stops_when_the_organisation_is_switched_off(app, db, tenant, super_admin):
    job, client = ready(db, super_admin, tenant), authenticate(TestClient(app), super_admin)
    tenant.is_active = False
    db.commit()
    assert client.get(f"/api/reports/exports/{job.public_id}/download?tenant_id={tenant.id}").status_code == 410


def test_download_needs_reports_export_still(app, db, tenant):
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    job, client = ready(db, manager, tenant), authenticate(TestClient(app), manager)
    manager.memberships[0].can_export = False
    db.commit()
    assert fetch(client, job).status_code == 403


def test_download_of_an_unfinished_expired_or_missing_file(owner_client, db, tenant, owner):
    waiting = make_export(db, owner, tenant)
    failed = make_export(db, owner, tenant, status="failed", request_hash="f")
    lapsed = ready(db, owner, tenant, request_hash="l", expires_at=utcnow() - timedelta(seconds=1))
    gone = ready(db, owner, tenant, request_hash="g")
    exports.file_path(gone).unlink()
    answers = [fetch(owner_client, job) for job in (waiting, failed, lapsed, gone)]
    assert [(r.status_code, r.json()["detail"]) for r in answers] == [
        (409, "This download isn't ready yet"), (409, "This download couldn't be prepared"),
        (410, "This download has expired. Download the report again."),
        (410, "This download has expired. Download the report again.")]
    db.refresh(gone)
    assert gone.status == "expired"
    [line] = lines(db, "reports.export_expired")  # a missing file is written down (ruling Q16)
    assert (line.target_id, line.details) == (gone.public_id, {
        "report": "call_detail", "format": "xlsx", "rows": 3, "reason": "missing"})


def test_a_download_never_creates_folders_and_a_missing_folder_is_a_missing_file(owner_client, db, tenant, owner):
    job = ready(db, owner, tenant)
    exports.remove_tenant_exports(tenant.id)  # the organisation's whole folder is gone
    assert not (exports.exports_root() / str(tenant.id)).exists()
    r = fetch(owner_client, job)
    assert (r.status_code, r.json()["detail"]) == (410, exports.EXPIRED_MESSAGE)
    assert not (exports.exports_root() / str(tenant.id)).exists()  # reading made nothing
    db.refresh(job)
    assert job.status == "expired"


def test_a_shared_template_job_stores_only_what_the_requester_may_see(db, tenant, owner, monkeypatch):
    from backend.services.reports import templates
    from tests.report_helpers import manager_role

    freeze(monkeypatch)
    tenant.department_extensions = {"billing": "201", "support": "202"}
    db.commit()
    template = make_template(db, owner, tenant, role_ids=(manager_role(db),),
                             filters={"caller_number": "+15550001111", "departments": ["billing", "support"]})
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    scope = scope_for(db, lead, tenant)
    ctx = render.report_context(db, scope, for_export=True)
    req = templates.template_request(db, scope, template, 1, None, True)
    job = exports.request_export(db, scope, "call_detail", req, ctx, "csv", 5_000, request=None,
                                 template_id=template.id)
    saved = ReportRequest.model_validate_json(job.request_json)
    assert "0001111" not in job.request_json and saved.filters.caller_number == "•••111"  # masked, as filters_for
    assert saved.filters.departments == ["support"] and saved.filters.mask_numbers  # narrowed
    assert (saved.filters.range, saved.filters.date_from, saved.filters.tenant_id) == ("custom", date(2026, 11, 18),
                                                                                      tenant.id)  # still pinned


def test_the_same_request_after_an_access_change_is_a_new_job(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])

    def ask_now():
        scope = scope_for(db, lead, tenant)
        ctx = render.report_context(db, scope, for_export=True)
        return exports.request_export(db, scope, "call_detail", ReportRequest(), ctx, "xlsx", 5_000, request=None)
    first = ask_now()
    assert ask_now().id == first.id
    lead.memberships[0].departments = ["support"]  # the waiting job's fingerprint is stale now: it will fail
    db.commit()
    assert ask_now().id != first.id
