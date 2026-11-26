import json
import threading
import time
from datetime import date, datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.database import Base, get_engine
from backend.models import MemberRole, ReportExport, Tenant, User
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports import exports, render
from tests.conftest import authenticate, make_call_log, make_member, make_tenant
from tests.report_helpers import audit_lines, freeze, make_export, make_template, scope_for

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


def test_an_operator_on_one_organisation_gets_a_job_of_their_own(super_admin_client, db, tenant, super_admin, calls,
                                                                 small):
    assert ask(super_admin_client, query=f"?tenant_id={tenant.id}").status_code == 202
    job = db.scalar(select(ReportExport))
    assert (job.user_id, job.membership_id, job.tenant_id) == (super_admin.id, None, tenant.id)
