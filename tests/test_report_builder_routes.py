"""Custom reports through every path (Project 5, Task 4): running, previewing, templates, audit, downloads at once and
in the background, and the same access rules on each."""
import csv
import dataclasses
import io
import json
import re
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from backend.database import run_migrations
from backend.models import AuditEvent, MemberRole, ReportExport, ReportTemplate
from backend.permissions import Cap
from backend.schemas.report_builder import HOURS_TOO_LONG, CustomDefinition
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import caller_numbers, roles
from backend.services.reports import custom, export_jobs, exports, fields, registry, render
from backend.services.reports.audit import audit_definition
from backend.services.reports.custom import build_custom
from backend.services.reports.exporters import to_csv, to_pdf, to_xlsx, truncated_note
from backend.services.reports.refusals import (
    CALLER_GROUP_NEEDS,
    ONE_ORGANISATION,
    PREPARING,
    CallerGroupRefused,
)
from backend.services.reports.render import RenderSpec
from backend.services.reports.templates import STALE_DEFINITION
from tests import test_reports_router
from tests.conftest import authenticate, make_member, make_tenant
from tests.report_helpers import audit_lines, context, freeze, make_export, make_template, report_call, scope_for
from tests.test_report_export_jobs import FakePool, outbox
from tests.test_report_exporters import pdf_text
from tests.test_reports_router import CSRF, DAY
from tests.test_roles import custom_role

calls, lead = test_reports_router.calls, test_reports_router.lead  # its fixtures, shared, not copied

DEF = {"columns": [{"field": "started_at"}, {"field": "caller_name", "label": "=HYPERLINK(\"x\")"}],
       "group_by": "department", "layout": "summary"}
TABLE = {**DEF, "group_by": "none", "layout": "table"}


def run(client, body):
    return client.post("/api/reports/custom", json=body, headers=CSRF)


def save(client, definition=DEF, name="Mine", **extra):
    return client.post("/api/reports/templates", json={"name": name, "report_key": "custom", "filters": DAY,
                                                       "definition": definition, **extra}, headers=CSRF)


def spec_of(db, user, tenant, req: ReportRequest, fmt="csv", **overrides) -> RenderSpec:
    """A custom download for `user` in `tenant`, with the fingerprint of their access now (as test_report_render)."""
    scope = scope_for(db, user, tenant)
    return RenderSpec(**{
        "tenant_id": tenant.id, "user_id": user.id, "membership_id": scope.membership_id, "report_key": "custom",
        "template_id": None, "request_json": req.model_dump_json(), "fmt": fmt, "row_cap": render.row_cap_for(fmt),
        "epoch": tenant.report_epoch, "mask_forced": False, "fingerprint": exports.scope_fingerprint(scope),
        **overrides})


def request_of(definition: dict, **filters) -> ReportRequest:
    return ReportRequest(filters=ReportFilters(**{**DAY, **filters}),
                         definition=CustomDefinition.model_validate(definition))


def reader(db, tenant, email="reader@test.com"):
    """A member who may run and download reports, without View call logs."""
    return make_member(db, tenant, email, custom_role(db, tenant, "Readers", Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT))


# --- running
def test_custom_runs_through_the_report_route(owner_client, calls):
    r = run(owner_client, {"filters": DAY, "definition": DEF})
    assert r.status_code == 200 and r.json()["key"] == "custom"
    r = run(owner_client, {"filters": DAY})
    assert (r.status_code, r.json()["detail"]) == (422, "Choose the report's columns.")
    r = owner_client.post("/api/reports/call_detail", json={"filters": DAY, "definition": DEF}, headers=CSRF)
    assert r.status_code == 422 and "Only a custom report takes columns." in r.text
    assert "custom" not in [x["key"] for x in owner_client.get("/api/reports").json()["reports"]]


def test_catalog_offers_only_the_fields_the_viewer_may_use(db, owner, tenant, owner_client):
    from backend.routers.reports import catalog

    narrow = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
    keys = [f.key for f in catalog(db=db, scope=narrow).fields]
    assert "ai_summary" not in keys and "action_items" not in keys and len(keys) == 20
    offered = owner_client.get("/api/reports").json()["fields"]
    assert len(offered) == 22
    assert {f["key"]: f for f in offered}["ai_summary"] == {
        "key": "ai_summary", "label": fields.FIELDS["ai_summary"].label, "kind": "text", "sortable": False,
        "aggregate": None, "encrypted": True}


def test_shared_custom_template_runs_in_viewer_scope(app, db, owner, tenant, lead, calls):
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=TABLE,
                      role_ids=[roles.builtin(db, "manager").id])
    body = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{t.id}/run", json={},
                                                    headers=CSRF).json()
    assert body["tables"][0]["total_rows"] == 1  # the support call only: the lead's access, not the owner's
    assert "illing" not in json.dumps(body["tables"])


def test_private_custom_template_of_colleague_is_404(app, db, owner, tenant, lead):
    other = make_tenant(db, "Other Corp", "other")
    other_owner = make_member(db, other, "boss@other.com", MemberRole.owner)
    c = authenticate(TestClient(app), lead)
    for t in (make_template(db, owner, tenant, report_key="custom", definition=DEF),        # a colleague's (AZ-13)
              make_template(db, other_owner, other, report_key="custom", definition=DEF)):  # another organisation's
        u = f"/api/reports/templates/{t.id}"
        assert c.get(u).status_code == 404
        assert c.post(f"{u}/run", json={}, headers=CSRF).status_code == 404
        assert c.post(f"{u}/export", json={"format": "csv"}, headers=CSRF).status_code == 404
        assert c.patch(u, json={"version": 1, "definition": TABLE}, headers=CSRF).status_code == 404
        assert c.post(f"{u}/clone", json={"name": "Mine now"}, headers=CSRF).status_code == 404


def test_sharee_cannot_change_a_definition(app, db, owner, tenant, lead):
    t = make_template(db, owner, tenant, report_key="custom", definition=DEF,
                      role_ids=[roles.builtin(db, "manager").id])
    r = authenticate(TestClient(app), lead).patch(f"/api/reports/templates/{t.id}",
                                                  json={"version": t.version, "definition": TABLE}, headers=CSRF)
    db.expire_all()
    assert r.status_code == 403 and db.get(ReportTemplate, t.id).definition["layout"] == "summary"


def test_saved_masked_sort_falls_back_not_500(app, db, owner, tenant, lead, calls, tmp_path):
    sorted_def = {**TABLE, "columns": [{"field": "caller_id"}, {"field": "started_at"}], "sort": "caller_id"}
    t = make_template(db, owner, tenant, report_key="custom", definition=sorted_def,
                      filters={**DAY, "caller_number": "+15550000001"}, role_ids=[roles.builtin(db, "manager").id])
    r = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
    assert r.status_code == 200  # Project 1 forced masking for a non-owner
    assert {c["key"]: c["sortable"] for c in r.json()["tables"][0]["columns"]}["caller_id"] is False
    # Project 3's forced masking, ad hoc and through the template: no ValidationError either way
    assert render.render_in(db, spec_of(db, owner, tenant, request_of(sorted_def), mask_forced=True),
                            tmp_path / "m.csv").rows == 2
    assert render.render_in(db, spec_of(db, owner, tenant, request_of(sorted_def), mask_forced=True,
                                        template_id=t.id), tmp_path / "t.csv").rows == 0  # its number: no calls


def test_caller_group_run_is_audited(owner_client, db, calls, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    d = {**DEF, "group_by": "caller", "columns": [{"field": "started_at", "label": "Secret"}]}
    assert run(owner_client, {"filters": DAY, "definition": d}).status_code == 200
    (line,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
    assert set(line.details) == {"rows", "filters", "definition"} and "Secret" not in json.dumps(line.details)
    assert line.details["definition"] == audit_definition(CustomDefinition.model_validate(d))
    assert run(owner_client, {"filters": DAY, "definition": DEF}).status_code == 200  # not by caller: no line
    assert len(audit_lines(db, "reports.top_callers_viewed")) == 1


def test_caller_group_template_run_is_audited(owner_client, db, owner, tenant, calls, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    by_caller = {**TABLE, "group_by": "caller"}
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=by_caller)
    assert owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).status_code == 200
    (line,) = audit_lines(db, "reports.top_callers_viewed")
    assert line.details["rows"] == 2 and line.details["definition"]["group_by"] == "caller"


@pytest.mark.parametrize(("definition", "word"), [(DEF, "calls"), ({**DEF, "layout": "chart_and_table"}, "calls"),
                                                  (TABLE, "rows")])
def test_the_all_organisations_cap_on_a_custom_report_names_what_it_counts(super_admin_client, calls, monkeypatch,
                                                                            definition, word):
    """A summary counts the calls it reads, not rows (final review M5); a table of calls has a row per call."""
    monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 1)
    r = super_admin_client.post("/api/reports/custom/export", headers=CSRF,
                                json={"filters": DAY, "format": "csv", "definition": definition})
    assert (r.status_code, r.json()["detail"]) == (422, f"Choose one organisation for downloads over 5,000 {word}")


def test_caller_group_refusals_over_http(super_admin_client, owner_client, db, owner, tenant, calls, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    by_caller = {**DEF, "group_by": "caller"}
    r = run(super_admin_client, {"filters": DAY, "definition": by_caller})  # all organisations
    assert (r.status_code, r.json()["detail"]) == (422, ONE_ORGANISATION)
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=by_caller)
    monkeypatch.setattr(custom, "refusal", lambda scope, d: CallerGroupRefused(CALLER_GROUP_NEEDS))
    r = owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (422, CALLER_GROUP_NEEDS)  # F4: a template's refusal is a 422
    r = owner_client.post(f"/api/reports/templates/{t.id}/export", json={"format": "csv"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (422, CALLER_GROUP_NEEDS)
    assert owner_client.get(f"/api/reports/templates/{t.id}").json()["problem"] == CALLER_GROUP_NEEDS  # the owner


def test_a_custom_template_a_sharee_cant_run_is_hidden_from_them(app, db, owner, tenant, monkeypatch):
    """F5: as P4 hid Top callers templates from people without View call logs."""
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    someone = reader(db, tenant)
    role_id = someone.memberships[0].role_id
    by_caller = make_template(db, owner, tenant, report_key="custom", definition={**DEF, "group_by": "caller"},
                              role_ids=[role_id], name="By caller")
    summaries_only = make_template(db, owner, tenant, report_key="custom", role_ids=[role_id], name="Summaries",
                                   definition={**TABLE, "columns": [{"field": "ai_summary"}]})
    fine = make_template(db, owner, tenant, report_key="custom", definition=DEF, role_ids=[role_id], name="Fine")
    c = authenticate(TestClient(app), someone)
    assert [s["id"] for s in c.get("/api/reports/templates").json()["shared"]] == [fine.id]
    for t in (by_caller, summaries_only):
        assert c.get(f"/api/reports/templates/{t.id}").status_code == 404
        assert c.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).status_code == 404


def test_stale_definition_refuses_not_drops(owner_client, db, owner, tenant, calls):
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY,
                      definition={**DEF, "columns": [{"field": "removed_in_an_upgrade"}]})
    r = owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (409, STALE_DEFINITION)
    r = owner_client.post(f"/api/reports/templates/{t.id}/export", json={"format": "csv"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (409, STALE_DEFINITION)
    opened = owner_client.get(f"/api/reports/templates/{t.id}").json()
    assert opened["problem"] == STALE_DEFINITION and opened["definition"]["columns"][0]["field"] == "removed_in_an_upgrade"
    # Editing it to a column still offered puts it right
    r = owner_client.patch(f"/api/reports/templates/{t.id}", json={"version": t.version, "definition": DEF},
                           headers=CSRF)
    assert r.status_code == 200 and r.json()["problem"] is None


def test_a_period_the_definition_cant_take_says_why(owner_client, db, owner, tenant):
    """F23: only an unreadable definition is STALE_DEFINITION; a runner's period too long for hours says so."""
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition={**DEF, "group_by": "hour"})
    r = owner_client.post(f"/api/reports/templates/{t.id}/run", headers=CSRF, json={
        "dates": {"range": "custom", "date_from": "2026-09-01", "date_to": "2026-10-20"}})
    assert (r.status_code, r.json()["detail"]) == (409, HOURS_TOO_LONG)


def test_editing_a_definition_bumps_the_version_and_clone_keeps_it(owner_client, db):
    saved = save(owner_client).json()
    assert saved["definition"]["group_by"] == "department"
    edited = {**DEF, "layout": "chart_and_table"}
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", json={"version": saved["version"],
                                                                          "definition": edited}, headers=CSRF)
    assert r.status_code == 200 and r.json()["version"] == saved["version"] + 1
    clone = owner_client.post(f"/api/reports/templates/{saved['id']}/clone", json={"name": "Copy"}, headers=CSRF)
    assert db.get(ReportTemplate, clone.json()["id"]).definition["layout"] == "chart_and_table"
    ready = owner_client.post("/api/reports/templates", json={"name": "R", "report_key": "call_detail"},
                              headers=CSRF).json()
    r = owner_client.patch(f"/api/reports/templates/{ready['id']}", json={"version": ready["version"],
                                                                          "definition": DEF}, headers=CSRF)
    assert r.status_code == 422 and "Only a custom report takes columns." in r.text
    r = owner_client.post("/api/reports/templates", json={"name": "R2", "report_key": "call_detail", "definition": DEF},
                          headers=CSRF)
    assert r.status_code == 422 and "Only a custom report takes columns." in r.text


def test_a_change_is_checked_against_the_template_as_it_will_be(owner_client):
    """The PATCH runs check_request on the stored filters and sort, overlaid by the change."""
    long = {"range": "custom", "date_from": "2026-09-01", "date_to": "2026-10-20"}
    saved = owner_client.post("/api/reports/templates", headers=CSRF, json={
        "name": "Long", "report_key": "custom", "filters": long, "definition": DEF}).json()
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", headers=CSRF,
                           json={"version": saved["version"], "definition": {**DEF, "group_by": "hour"}})
    assert (r.status_code, r.json()["detail"]) == (422, HOURS_TOO_LONG)
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", headers=CSRF,
                           json={"version": saved["version"], "sort": "duration_seconds"})  # not one of its columns
    assert r.status_code == 422 and "Sort by one of the report's columns." in r.text


def test_the_builders_sort_wins_after_a_header_click_save(owner_client, calls):
    """F15: the builder saves sort null, so the definition's sort rules again."""
    cols = {**TABLE, "columns": [{"field": "started_at"}, {"field": "department"}]}
    saved = save(owner_client, cols).json()
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", headers=CSRF,
                           json={"version": saved["version"], "sort": "started_at", "desc": True})  # a header click
    version = r.json()["version"]
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", headers=CSRF, json={
        "version": version, "sort": None, "desc": True, "definition": {**cols, "sort": "department", "desc": False}})
    assert r.status_code == 200 and r.json()["sort"] is None
    rows = owner_client.post(f"/api/reports/templates/{saved['id']}/run", json={}, headers=CSRF).json()
    assert [row["department"] for row in rows["tables"][0]["rows"]] == ["Billing", "Support"]


def test_definition_size_and_kind_are_checked_on_save(owner_client, monkeypatch):
    assert save(owner_client, None).status_code == 422  # custom without a definition
    monkeypatch.setattr(fields, "DEFINITION_BYTES", 200)  # read at call time
    big = {**DEF, "columns": [{"field": k, "label": "ب" * 60} for k in ("started_at", "caller_name")]}
    r = save(owner_client, big)
    assert r.status_code == 422 and "This report is too large to save." in r.text


def test_audit_never_records_custom_labels(owner_client, db, calls, monkeypatch):
    label = "Secret label 42"
    d = {**TABLE, "columns": [{"field": "caller_name", "label": label}]}
    saved = save(owner_client, d).json()
    tid = saved["id"]
    d2 = {**d, "columns": [{"field": "caller_name", "label": label + " too"}]}
    owner_client.patch(f"/api/reports/templates/{tid}", json={"version": saved["version"], "definition": d2},
                       headers=CSRF)
    owner_client.post(f"/api/reports/templates/{tid}/clone", json={"name": "Copy"}, headers=CSRF)
    owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "csv", "definition": d},
                      headers=CSRF)
    owner_client.post(f"/api/reports/templates/{tid}/export", json={"format": "csv"}, headers=CSRF)
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)  # the same download, queued for the worker
    owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "xlsx", "definition": d},
                      headers=CSRF)
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
    with_definition = {"reports.template_saved", "reports.template_changed", "reports.template_cloned",
                       "reports.exported", "reports.export_requested"}
    assert {e.action for e in lines} >= with_definition
    assert all(label not in json.dumps(e.details) for e in lines)
    for e in lines:
        if e.action in with_definition:
            assert e.details["definition"] == audit_definition(CustomDefinition.model_validate(d)), e.action


# --- downloads
def test_custom_download_is_named_by_key_and_time(owner_client, calls):
    r = owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "xlsx", "definition": DEF},
                          headers=CSRF)
    assert re.fullmatch(r'attachment; filename="custom-\d{8}-\d{6}\.xlsx"', r.headers["content-disposition"])
    r = owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "csv"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (422, "Choose the report's columns.")


def test_caller_grouping_before_the_backfill_says_so(owner_client, db, owner, tenant, calls, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: False)
    body = {"filters": DAY, "definition": {**DEF, "group_by": "caller"}}
    r = run(owner_client, body)
    assert r.status_code == 200 and r.json()["preparing"] is True and r.json()["tables"] == []
    assert r.json()["title"] == "Custom report"
    r = owner_client.post("/api/reports/custom/export", json={**body, "format": "csv"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (409, PREPARING)
    t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=body["definition"])
    assert owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).json()["preparing"] is True
    r = owner_client.post(f"/api/reports/templates/{t.id}/export", json={"format": "csv"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (409, PREPARING)
    assert audit_lines(db, "reports.top_callers_viewed") == []  # nothing shown, nothing recorded


def test_render_builds_a_custom_report(db, owner, tenant, calls, tmp_path, monkeypatch):
    outcome = render.render_in(db, spec_of(db, owner, tenant, request_of(DEF)), tmp_path / "out.csv")
    lines = (tmp_path / "out.csv").read_text(encoding="utf-8-sig").splitlines()
    assert outcome.rows == 2 and lines[0] == "Department,Calls"
    with_summary = {**TABLE, "columns": [{"field": "started_at"}, {"field": "ai_summary"}]}
    monkeypatch.setattr(fields, "ENCRYPTED_ROW_LIMIT", 1)  # 5,000 in production; the note names whichever applies
    outcome = render.render_in(db, spec_of(db, owner, tenant, request_of(with_summary)), tmp_path / "one.csv")
    last = list(csv.reader(io.StringIO((tmp_path / "one.csv").read_text(encoding="utf-8-sig"))))[-1]
    assert outcome.rows == 1 and last == [truncated_note(1)]


def test_a_grouped_table_counts_only_rows(db, owner, tenant, calls, tmp_path):
    """F2: headings and subtotals are lines of the file, never rows of the count."""
    grouped = {**TABLE, "group_by": "department", "columns": [{"field": "started_at"}, {"field": "duration_seconds"}]}
    for fmt in ("csv", "xlsx", "pdf"):
        outcome = render.render_in(db, spec_of(db, owner, tenant, request_of(grouped), fmt), tmp_path / f"g.{fmt}")
        assert outcome.rows == 2, fmt


def test_background_pdf_of_a_grouped_custom_table(db, owner, tenant, calls, tmp_path):
    """F2 / F11: the streamed PDF rebuilds its groups and keeps the chart."""
    grouped = {**TABLE, "group_by": "department", "columns": [{"field": "started_at"}, {"field": "duration_seconds"}]}
    render.render_in(db, spec_of(db, owner, tenant, request_of(grouped), "pdf"), tmp_path / "g.pdf")
    words = pdf_text((tmp_path / "g.pdf").read_bytes())
    assert "Billing" in words and "Support" in words and "Subtotal: 1 call" in words and "Total: 2 calls" in words
    charted = {**DEF, "layout": "chart_and_table"}
    render.render_in(db, spec_of(db, owner, tenant, request_of(charted), "pdf"), tmp_path / "c.pdf")
    assert "Calls by department" in pdf_text((tmp_path / "c.pdf").read_bytes())


def test_render_refuses_in_its_own_words(db, tenant, calls, tmp_path, monkeypatch):
    """The worker fails such a job with the refusal's words (export_jobs), never as a generic error."""
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    someone = reader(db, tenant)
    with pytest.raises(CallerGroupRefused):
        render.render_in(db, spec_of(db, someone, tenant, request_of({**DEF, "group_by": "caller"})),
                         tmp_path / "x.csv")
    assert not (tmp_path / "x.csv").exists()


async def test_a_custom_refusal_fails_the_job_in_its_own_words(engine, db, tenant, owner):
    job = make_export(db, owner, tenant, report_key="custom", request_json=request_of(DEF).model_dump_json())
    pool = FakePool(error=CallerGroupRefused(CALLER_GROUP_NEEDS))
    await export_jobs.run_next(sessionmaker(bind=engine, expire_on_commit=False), pool)
    db.refresh(job)
    assert (job.status, job.error, job.attempts) == ("failed", CALLER_GROUP_NEEDS, 1)
    assert audit_lines(db, "reports.export_failed")[-1].details["reason"] == "refused"


async def test_the_ready_email_names_the_custom_report(engine, db, tenant, owner, monkeypatch):
    sent = outbox(monkeypatch)
    make_export(db, owner, tenant, report_key="custom", request_json=request_of(DEF).model_dump_json())
    await export_jobs.run_next(sessionmaker(bind=engine, expire_on_commit=False), FakePool())
    [(_config, _to, subject, text_body, _html)] = sent
    assert subject.endswith("Your Custom report download is ready") and "Custom report" in text_body


def test_large_custom_export_goes_to_the_worker(owner_client, db, calls, monkeypatch):
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 2)  # counted as the 2 matching calls (count(*)), not groups
    built = []
    monkeypatch.setattr(registry, "CUSTOM", dataclasses.replace(  # report_def reads CUSTOM at call time
        registry.CUSTOM, build=lambda *a, **k: built.append(a) or pytest.fail("built inline")))
    r = owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "csv",
                                                              "definition": {**DEF, "group_by": "outcome"}},
                          headers=CSRF)
    assert r.status_code == 202 and built == []
    assert r.json()["title"] == "Custom report"  # report_def's title, as the ready email reads it
    job = db.scalars(select(ReportExport)).one()
    assert job.report_key == "custom" and json.loads(job.request_json)["definition"]["group_by"] == "outcome"
    assert owner_client.get("/api/reports/exports").json()[0]["title"] == "Custom report"


def test_masked_output_has_no_full_number_anywhere(db, owner, tenant, monkeypatch):
    """Moved here from Task 5 (it needs build_custom). F9: a caller-ID name made of digits is blanked too."""
    freeze(monkeypatch)
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
    report_call(db, tenant, caller_id="+971505550101", callback_number="+971505550222", caller_e164="+971505550101",
                caller_name="+971505550333")
    for layout in ("table", "chart_and_table"):
        d = CustomDefinition(columns=[{"field": "caller_id"}, {"field": "callback_number"}, {"field": "caller_name"},
                                      {"field": "started_at"}], group_by="caller", layout=layout)
        r = build_custom(db, scope_for(db, owner, tenant), ReportRequest(
            filters=ReportFilters(mask_numbers=True), definition=d), context(for_export=True))
        with zipfile.ZipFile(io.BytesIO(to_xlsx(r))) as z:
            xml = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
        for out in ("".join(to_csv(r)), xml, pdf_text(to_pdf(r)), r.model_dump_json()):
            for number in ("5550101", "5550222", "5550333"):
                assert number not in out, layout


def test_upgrading_adds_the_definition_column(engine):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE report_templates DROP COLUMN definition"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert "definition" in {r[1] for r in conn.execute(text("PRAGMA table_info(report_templates)"))}


def test_every_lookup_by_key_knows_the_custom_report():
    assert registry.report_def("custom") is registry.CUSTOM and registry.report_def("nope") is None
    assert registry.report_def("call_detail") is registry.REPORTS["call_detail"]
    assert "custom" not in registry.REPORTS


# --- fix round 1 (I2): saving, changing and copying refuse a custom report the person couldn't run
def builder_without_call_logs(app, db, tenant):
    """A member who may build reports but not View call logs, and their client."""
    member = make_member(db, tenant, "builder@test.com",
                         custom_role(db, tenant, "Builders", Cap.REPORTS_VIEW, Cap.REPORTS_BUILD))
    return member, authenticate(TestClient(app), member)


BY_CALLER = {**DEF, "group_by": "caller"}


def test_saving_a_caller_grouped_report_without_call_logs_is_refused(app, db, tenant):
    _, c = builder_without_call_logs(app, db, tenant)
    r = save(c, BY_CALLER)
    assert (r.status_code, r.json()["detail"]) == (422, CALLER_GROUP_NEEDS)
    assert db.scalars(select(ReportTemplate)).all() == []
    assert save(c, DEF).status_code == 201  # the same report by department is theirs to save


def test_changing_a_report_into_caller_grouping_without_call_logs_is_refused(app, db, tenant):
    member, c = builder_without_call_logs(app, db, tenant)
    t = make_template(db, member, tenant, report_key="custom", filters=DAY, definition=DEF)
    r = c.patch(f"/api/reports/templates/{t.id}", json={"version": t.version, "definition": BY_CALLER}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (422, CALLER_GROUP_NEEDS)
    db.expire_all()
    stored = db.get(ReportTemplate, t.id)
    assert (stored.definition["group_by"], stored.version) == ("department", t.version)  # nothing kept


def test_copying_a_caller_grouped_report_without_call_logs_is_refused(app, db, tenant):
    member, c = builder_without_call_logs(app, db, tenant)  # saved while they still had call logs, say
    t = make_template(db, member, tenant, report_key="custom", filters=DAY, definition=BY_CALLER)
    r = c.post(f"/api/reports/templates/{t.id}/clone", json={"name": "Copy"}, headers=CSRF)
    assert (r.status_code, r.json()["detail"]) == (422, CALLER_GROUP_NEEDS)
    assert len(db.scalars(select(ReportTemplate)).all()) == 1


def test_validator_refusals_are_about_the_whole_request(owner_client, monkeypatch):
    """I1: the screen shows a loc ["body"] item's words as the error (lib/errors.ts bodyMessage)."""
    saved = save(owner_client).json()
    monkeypatch.setattr(fields, "DEFINITION_BYTES", 200)
    big = {**DEF, "columns": [{"field": k, "label": "ب" * 60} for k in ("started_at", "caller_name")]}
    r = owner_client.patch(f"/api/reports/templates/{saved['id']}", json={"version": saved["version"],
                                                                          "definition": big}, headers=CSRF)
    [item] = r.json()["detail"]
    assert (r.status_code, item["loc"], item["msg"]) == (422, ["body"], "Value error, This report is too large to save.")
    r = run(owner_client, {"filters": {"range": "custom", "date_from": "2026-09-01", "date_to": "2026-10-20"},
                           "definition": {**DEF, "group_by": "hour"}})
    [item] = r.json()["detail"]
    assert (r.status_code, item["loc"], item["msg"]) == (422, ["body"], f"Value error, {HOURS_TOO_LONG}")
