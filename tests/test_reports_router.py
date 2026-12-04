import csv
import json
import io
import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic_core import PydanticSerializationError
from sqlalchemy import select

from backend.middleware.rate_limit import LIMIT_EXCEEDED, limiter
from backend.models import AuditEvent, Disposition, MemberRole, ReportTemplate
from backend.permissions import Cap
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import caller_data, local_time
from backend.services.scope import resolve_scope
from backend.services.reports import exports, registry
from backend.services.reports.audit import audit_filters
from backend.services.reports.registry import REPORTS
from tests.conftest import authenticate, make_call_log, make_member, make_tenant
from tests.report_helpers import numbers_ready
from tests.test_roles import custom_role

CSRF = {"X-CSRF-Token": "test-csrf-token"}  # what authenticate() sets
DAY = {"range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20"}  # make_call_log's default day


def put_through(department):
    return [{"department": department, "style": "cold", "outcome": "put_through", "notes_due": False}]


@pytest.fixture
def calls(db, tenant):
    """A billing call and a support call, both put through, on 20 Oct 2026."""
    return [make_call_log(db, tenant, disposition=Disposition.transferred, department=d,
                          transfer_attempts=put_through(d), caller_id=number)
            for d, number in (("billing", "+15550001111"), ("support", "+15550002222"))]


@pytest.fixture
def lead(db, tenant):
    """A Manager who sees only support."""
    return make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])


@pytest.fixture
def quiet(db, tenant):
    """A Manager whose "can export" switch is off."""
    return make_member(db, tenant, "quiet@test.com", MemberRole.manager, can_export=False)


@pytest.fixture
def directory(db, tenant):
    tenant.department_extensions = {"billing": "1001", "support": "1002", "front_desk": "1003"}
    tenant.staff_directory = [{"name": "Sara Ali", "extension": "201", "department": "billing"},
                              {"name": "Omar Haddad", "extension": "202", "department": "support"},
                              {"name": "Lina Park", "extension": "203", "department": None}]
    db.commit()


def run(client, key="call_detail", filters=DAY, query=""):
    return client.post(f"/api/reports/{key}{query}", json={"filters": filters}, headers=CSRF)


def test_the_catalogue_lists_the_reports_departments_and_people(owner_client, directory):
    body = owner_client.get("/api/reports").json()
    assert [(r["key"], r["title"]) for r in body["reports"]] == [
        ("department_summary", "Department summary"), ("messages_and_missed", "Messages and missed calls"),
        ("put_through", "Put through"), ("call_detail", "Call detail"), ("period_summary", "Period summary"),
        ("peak_hours", "Peak hours"), ("top_callers", "Top and repeat callers"),
        ("caller_history", "Caller history"), ("spam_and_blocked", "Spam and blocked"),
        ("staff_dial_out", "Staff dial-out")]
    assert body["departments"] == [{"key": "billing", "label": "Billing"}, {"key": "front_desk", "label": "Front desk"},
                                   {"key": "support", "label": "Support"}, {"key": "none", "label": "No department"}]
    assert body["people"] == ["Lina Park", "Omar Haddad", "Sara Ali"]
    assert body["can_export"] is True


def test_a_department_limited_manager_is_offered_only_their_departments(app, lead, directory):
    body = authenticate(TestClient(app), lead).get("/api/reports").json()
    assert body["departments"] == [{"key": "support", "label": "Support"}]  # no "none", no other department's name
    assert body["people"] == ["Omar Haddad"]


def test_without_the_export_switch_a_manager_can_view_but_not_download(app, quiet):
    assert authenticate(TestClient(app), quiet).get("/api/reports").json()["can_export"] is False


def test_a_report_names_its_organisation_author_and_time_zone(owner_client, db, tenant, calls):
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    body = run(owner_client, "department_summary").json()
    assert (body["key"], body["title"]) == ("department_summary", "Department summary")
    assert (body["organisation"], body["generated_by"], body["time_zone"]) == ("Test Corp", "Owner", "Asia/Dubai")


def test_reports_label_departments_as_the_dashboard_does(owner_client, db, tenant, directory):
    make_call_log(db, tenant, department="front_desk")
    rows = run(owner_client, "department_summary").json()["tables"][0]["rows"]
    assert [row["department"] for row in rows] == ["Front desk"]


def test_a_limited_manager_never_sees_another_departments_calls(app, owner_client, lead, calls):
    lead_client = authenticate(TestClient(app), lead)
    assert [run(c).json()["tables"][0]["total_rows"] for c in (owner_client, lead_client)] == [2, 1]


def test_the_filters_cannot_name_another_organisation(owner_client, db, calls):
    other = make_tenant(db, "Other", "other")
    make_call_log(db, other)
    body = run(owner_client, filters={**DAY, "tenant_id": other.id}).json()
    assert body["organisation"] == "Test Corp" and body["tables"][0]["total_rows"] == 2


def test_an_operator_naming_no_organisation_sees_them_all(super_admin_client, db, calls):
    make_call_log(db, make_tenant(db, "Other", "other"))
    body = run(super_admin_client).json()
    assert (body["organisation"], body["time_zone"], body["tables"][0]["total_rows"]) == ("All organisations", "UTC", 3)


def test_an_operator_on_one_organisation_reads_its_day_in_its_zone(super_admin_client, db, harbourline, monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    make_call_log(db, harbourline, started_at=datetime(2026, 11, 23, 20, 30))  # 00:30 on 24 Nov in Dubai
    make_call_log(db, harbourline, started_at=datetime(2026, 11, 23, 19, 30))  # 23:30 on 23 Nov in Dubai
    body = run(super_admin_client, filters={"range": "today"}, query=f"?tenant_id={harbourline.id}").json()
    assert (body["organisation"], body["time_zone"], body["period_label"]) == \
        ("Harbourline Logistics", "Asia/Dubai", "24 Nov 2026")
    assert body["tables"][0]["total_rows"] == 1


def test_across_organisations_an_operator_reads_the_shared_zone_or_utc(super_admin_client, db, harbourline, bluebay):
    assert run(super_admin_client, "department_summary").json()["time_zone"] == "UTC"  # Dubai and London
    bluebay.time_zone = "Asia/Dubai"
    db.commit()
    assert run(super_admin_client, "department_summary").json()["time_zone"] == "Asia/Dubai"


def test_across_mixed_zones_an_operator_reads_their_own_zone(super_admin_client, db, super_admin, harbourline, bluebay):
    super_admin.time_zone = "Asia/Tokyo"
    db.commit()
    assert run(super_admin_client, "department_summary").json()["time_zone"] == "Asia/Tokyo"


def test_an_unknown_report_is_not_found(owner_client):
    resp = run(owner_client, "nope", filters={})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")


def test_staff_cannot_open_reports(staff_client):
    assert staff_client.get("/api/reports").status_code == 403


def export(client, fmt, **filters):
    return client.post("/api/reports/call_detail/export", json={"filters": {**DAY, **filters}, "format": fmt},
                       headers=CSRF)


def test_a_csv_download_is_the_reports_rows(owner_client, calls):
    resp = export(owner_client, "csv")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    assert re.fullmatch(r'attachment; filename="call-detail-\d{8}-\d{6}\.csv"', resp.headers["content-disposition"])
    assert len(list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))) == 3  # header and two calls


def test_excel_and_pdf_downloads_open(owner_client, calls):
    xlsx = export(owner_client, "xlsx")
    assert xlsx.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert load_workbook(io.BytesIO(xlsx.content)).active.max_row == 3  # header and two calls; Call detail has no total row
    pdf = export(owner_client, "pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content[:4] == b"%PDF"


def test_a_download_follows_the_sort_on_screen(owner_client, calls):
    def numbers(**sort):
        resp = owner_client.post("/api/reports/call_detail/export", json={"filters": DAY, "format": "csv", **sort},
                                 headers=CSRF)
        assert resp.status_code == 200
        return [row[1].lstrip("'") for row in list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))[1:]]
    assert numbers() == ["+15550002222", "+15550001111"]  # newest first, the later call breaking the tie
    assert numbers(sort="caller_id", desc=False) == ["+15550001111", "+15550002222"]
    assert numbers(sort="caller_id", desc=True) == ["+15550002222", "+15550001111"]


def test_a_masked_download_ignores_a_caller_sort(owner_client, calls):
    resp = owner_client.post("/api/reports/call_detail/export", headers=CSRF, json={
        "filters": {**DAY, "mask_numbers": True}, "format": "csv", "sort": "caller_id", "desc": False})
    numbers = [row[1] for row in list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))[1:]]
    assert numbers == ["•••222", "•••111"]  # newest first; sorted by number it would be 111, 222


def test_dates_at_the_calendars_edges_are_refused_not_a_crash(owner_client):
    edge = {"range": "custom", "date_from": "9999-12-30", "date_to": "9999-12-31"}
    resp = run(owner_client, filters=edge)
    assert resp.status_code == 422 and "Choose dates from 2000 to 2099." in resp.text
    assert export(owner_client, "csv", **edge).status_code == 422


def test_every_download_is_audited_without_the_callers_number(owner_client, db, tenant, calls):
    export(owner_client, "csv", caller_number="+15550001111")
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()
    assert event.details == {"report": "call_detail", "format": "csv", "rows": 1, "filters": {
        "range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20", "tenant_id": tenant.id,
        "caller_number": "•••111"}}
    listed = owner_client.get("/api/audit-events", params={"category": "reports"}).json()["items"]
    assert [e["action"] for e in listed] == ["reports.exported"]


def test_a_masked_download_never_carries_a_full_number(owner_client, calls):
    text = export(owner_client, "csv", mask_numbers=True).content.decode("utf-8-sig")
    assert "5550001111" not in text and "•••111" in text


def test_without_the_export_switch_downloads_are_refused(app, quiet, calls):
    assert export(authenticate(TestClient(app), quiet), "csv").status_code == 403


def test_run_report_31st_call_429(app, owner_client, lead, calls):
    assert [run(owner_client).status_code for _ in range(30)] == [200] * 30
    resp = run(owner_client)
    assert (resp.status_code, resp.json()["detail"]) == (429, LIMIT_EXCEEDED)
    assert int(resp.headers["Retry-After"]) > 0
    assert run(authenticate(TestClient(app), lead)).status_code == 200  # the same address, another person


def test_downloads_are_limited_per_person(app, owner_client, lead, calls):
    assert [export(owner_client, "csv").status_code for _ in range(11)] == [200] * 10 + [429]
    assert export(authenticate(TestClient(app), lead), "csv").status_code == 200


def test_a_limited_manager_never_sees_another_departments_people(app, lead, directory, calls):
    body = run(authenticate(TestClient(app), lead), "department_summary",
               filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]}).json()
    assert "Person: Omar Haddad" in body["chips"]
    assert "Sara Ali" not in json.dumps(body, ensure_ascii=False)


def test_a_name_listed_in_two_departments_counts_as_the_viewers(app, db, tenant, lead, directory):
    tenant.staff_directory = [*tenant.staff_directory,
                              {"name": "Sara Ali", "extension": "204", "department": "support"}]
    db.commit()
    lead_client = authenticate(TestClient(app), lead)
    assert "Sara Ali" in lead_client.get("/api/reports").json()["people"]
    chips = run(lead_client, "department_summary", filters={**DAY, "people": ["Sara Ali"]}).json()["chips"]
    assert "Person: Sara Ali" in chips


def test_asking_only_for_other_departments_people_shows_no_calls(app, lead, directory, calls):
    lead_client = authenticate(TestClient(app), lead)
    detail = run(lead_client, "call_detail", filters={**DAY, "people": ["Sara Ali"]}).json()
    assert detail["tables"][0]["total_rows"] == 0  # not the support call, which went to no one by name
    assert "Person: none in your departments" in detail["chips"] and "Person: any" not in detail["chips"]
    put = run(lead_client, "put_through", filters={**DAY, "people": ["Sara Ali"]}).json()
    assert [t["rows"] for t in put["tables"]] == [[], []]


def test_call_detail_limited_hides_other_department_put_through_to(app, db, tenant, owner_client, lead, directory):
    declined = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
    make_call_log(db, tenant, disposition=Disposition.transferred, department="billing", put_through_to="Sam Lee",
                  transferred_to_extension="1001", transfer_attempts=[declined, *put_through("billing")])
    lead_client = authenticate(TestClient(app), lead)
    body = lead_client.post("/api/reports/call_detail", headers=CSRF,
                            json={"filters": DAY, "sort": "put_through_to"}).json()
    (row,) = body["tables"][0]["rows"]  # in view: it was offered to support
    assert (row["put_through_to"], row["transferred_to_extension"]) == ("Other departments", None)
    assert "Sam Lee" not in json.dumps(body, ensure_ascii=False)
    assert "put_through_to" not in [c["key"] for c in body["tables"][0]["columns"] if c["sortable"]]
    assert run(owner_client).json()["tables"][0]["rows"][0]["put_through_to"] == "Sam Lee"


def test_call_detail_limited_cannot_sort_by_department_or_put_through_to(app, db, tenant, owner_client, lead, directory):
    declined = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
    for hour, department in ((8, "billing"), (9, "support"), (10, "front_desk")):  # department order is opposite to time
        make_call_log(db, tenant, disposition=Disposition.transferred, department=department, put_through_to="Sam Lee",
                      started_at=datetime(2026, 10, 20, hour), transfer_attempts=[declined, *put_through(department)])
    lead_client = authenticate(TestClient(app), lead)

    def sorted_by(client, key):
        return client.post("/api/reports/call_detail", headers=CSRF,
                           json={"filters": DAY, "sort": key, "desc": False}).json()["tables"][0]

    def hours(table):
        return [row["started_at"] for row in table["rows"]]

    for key in ("department", "put_through_to"):  # a hand-edited link: newest first, and the column says so
        table = sorted_by(lead_client, key)
        assert hours(table) == sorted(hours(table), reverse=True) and len(table["rows"]) == 3
        assert key not in [c["key"] for c in table["columns"] if c["sortable"]]
    owner_table = sorted_by(owner_client, "department")
    assert [row["department"] for row in owner_table["rows"]] == ["Billing", "Front desk", "Support"]
    assert "department" in [c["key"] for c in owner_table["columns"] if c["sortable"]]


def test_no_reports_audit_line_contains_number_or_name_filter(app, owner_client, lead, db, directory, calls):
    export(owner_client, "csv", caller_number="+15550001111")
    export(owner_client, "xlsx", caller_number="+1555000", caller_match="starts_with")
    export(owner_client, "csv", caller_number="Ahmed Ali", caller_match="starts_with", people=["Ahmed Ali"],
           departments=["Ahmed Ali"])
    export(authenticate(TestClient(app), lead), "csv", people=["Sara Ali"])
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
    assert len(lines) == 4
    for line in lines:
        details = json.dumps(line.details, ensure_ascii=False)
        assert not any(typed in details for typed in ("5550001111", "+1555000", "Ahmed", "Sara Ali"))


# --- Project 4, Task 3: who may run a report, the number list, "Preparing" and the audit
def test_number_list_is_never_serialised():
    f = ReportFilters(number_list=["0501234567"])
    assert f.number_list == ["0501234567"]
    for dump in (f.model_dump, f.model_dump_json, lambda: ReportRequest(filters=f).model_dump_json(),
                 lambda: f.model_copy(update={"range": "today"}).model_dump(mode="json")):
        with pytest.raises(PydanticSerializationError):  # fails closed: never written, never silently dropped
            dump()
    assert "number_list" not in ReportFilters().model_dump() and "number_list" not in ReportFilters().model_dump_json()


def test_reports_needing_caller_numbers_wait_for_the_backfill(owner_client, db, calls):
    body = run(owner_client, "top_callers").json()
    assert body["preparing"] is True and body["tables"] == [] and body["chips"][0] == "Date: 20 Oct 2026"
    assert run(owner_client, "call_detail", filters={**DAY, "number_list": ["+15550001111"]}).json()["preparing"] is True
    resp = owner_client.post("/api/reports/top_callers/export", json={"filters": DAY, "format": "csv"}, headers=CSRF)
    assert (resp.status_code, resp.json()["detail"]) == (
        409, "Caller numbers are still being prepared. Try again in a few minutes.")
    numbers_ready(db)
    assert run(owner_client, "top_callers").json()["preparing"] is False


def test_the_number_list_matches_exactly_after_normalising(owner_client, db, tenant, calls):
    numbers_ready(db)
    filters = {**DAY, "number_list": ["Phone", "+1 555 000 1111", "+15550001111", ""]}
    assert run(owner_client, filters=filters).json()["tables"][0]["total_rows"] == 1


def test_a_list_of_nothing_readable_is_refused_not_widened(owner_client, db, calls):
    numbers_ready(db)
    resp = run(owner_client, filters={**DAY, "number_list": ["Phone", "anonymous", "201"]})
    assert (resp.status_code, resp.json()["detail"]) == (422, "None of these are phone numbers.")


def test_number_list_over_cap_rejected(owner_client):
    assert run(owner_client, filters={**DAY, "number_list": ["+971501234567"] * 5_001}).status_code == 422
    big = '{"filters": {"number_list": ["' + "1" * 1_048_600 + '"]}}'
    resp = owner_client.post("/api/reports/call_detail", content=big,
                             headers={**CSRF, "Content-Type": "application/json"})
    assert (resp.status_code, resp.json()["detail"]) == (413, "A list of caller numbers can be up to 1 MB.")
    assert resp.headers.get("x-content-type-options") == "nosniff"  # inside the security headers (F19)


def test_chunked_body_without_length_is_refused(owner_client):
    for url in ("/api/reports/call_detail", "/api/reports/call_detail/export", "/api/reports/templates"):
        chunks = iter([b'{"filters": {"number_list": ["', b"1" * 1_048_600, b'"]}}'])  # no Content-Length: chunked
        resp = owner_client.post(url, content=chunks, headers={**CSRF, "Content-Type": "application/json"})
        assert (resp.status_code, resp.json()["detail"]) == (411, "Send the request with its length."), url


def test_the_body_limit_leaves_reads_and_other_paths_alone(owner_client):
    assert owner_client.get("/api/reports").status_code == 200
    resp = owner_client.post("/api/auth/logout", content=iter([b"{}"]),
                             headers={**CSRF, "Content-Type": "application/json"})
    assert resp.status_code != 411


def test_caller_reports_and_lists_need_one_organisation(super_admin_client, db, calls):
    numbers_ready(db)
    resp = run(super_admin_client, "top_callers")
    assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation for this report.")
    resp = run(super_admin_client, filters={**DAY, "number_list": ["+15550001111"]})
    assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation to use a list of caller numbers.")


def test_caller_reports_need_calls_view(app, db, tenant, calls):
    viewer = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Report reader", Cap.REPORTS_VIEW))
    reader = authenticate(TestClient(app), viewer)
    assert "top_callers" not in [r["key"] for r in reader.get("/api/reports").json()["reports"]]
    assert run(reader, "top_callers").status_code == 404
    assert run(reader, "call_detail").status_code == 200
    reader_role = custom_role(db, tenant, "Report downloader", Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT)
    downloader = authenticate(TestClient(app), make_member(db, tenant, "dl@test.com", reader_role))
    resp = downloader.post("/api/reports/top_callers/export", json={"filters": DAY, "format": "csv"}, headers=CSRF)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")


def test_a_download_with_a_list_is_never_queued(owner_client, db, calls, monkeypatch):
    """Task 2's deferred gap: a queued job would drop the list and cover everything in scope."""
    numbers_ready(db)
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
    resp = export(owner_client, "csv", number_list=["+15550001111"])
    assert (resp.status_code, resp.json()["detail"]) == (
        422, "A download with a list of caller numbers can be up to 5,000 rows. Choose fewer dates or numbers.")
    assert export(owner_client, "csv").status_code == 202  # without the list it still queues


def test_check_refuses_a_queued_list_and_normalises_one_run(db, tenant, owner):
    scope = resolve_scope(db, owner, tenant.id)
    with pytest.raises(registry.Refused) as refused:
        registry.check(REPORTS["call_detail"], ReportFilters(number_list=["+15550001111"]), scope, queued=True)
    assert (refused.value.status, refused.value.detail) == (422, registry.LIST_TOO_BIG_TO_QUEUE)
    checked = registry.check(REPORTS["call_detail"], ReportFilters(number_list=["+1 555 000 1111", "+15550001111"]),
                             scope)
    assert checked.number_list == ["+15550001111"] and checked.tenant_id == tenant.id


def test_audit_filters_keeps_flags_and_counts_only():
    f = ReportFilters(caller_name="Sam Smith", caller_company="Globex", caller_reference="INV-10",
                      number_list=["+971501234567", "+971501234568"], min_wait_seconds=10, time_from="09:00",
                      time_to="12:00", caller_number="+971501234567")
    kept = audit_filters(f)
    assert {k: kept[k] for k in ("caller_name", "caller_company", "caller_reference", "number_list")} == {
        "caller_name": True, "caller_company": True, "caller_reference": True, "number_list": 2}
    assert (kept["min_wait_seconds"], kept["time_from"], kept["time_to"]) == (10, "09:00", "12:00")
    assert "Sam" not in str(kept) and "1234567" not in str(kept)
    assert audit_filters(ReportFilters(period_by="week", max_wait_seconds=30)) == {
        "period_by": "week", "max_wait_seconds": 30}
    assert "number_list" not in audit_filters(ReportFilters())


def test_no_reports_audit_line_contains_a_list_or_text_filter(owner_client, db, calls):
    numbers_ready(db)
    assert export(owner_client, "csv", caller_name="John Smith", caller_number="+15550001111",
                  number_list=["+15550001111"]).status_code == 200
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
    assert lines and not any(s in str(e.details) for e in lines for s in ("John", "Smith", "5550001111"))


def test_template_never_saves_number_list(owner_client, db):
    """Project 1's save route: whatever the body's filters hold, the stored template has no list."""
    resp = owner_client.post("/api/reports/templates", headers=CSRF, json={
        "name": "T", "report_key": "call_detail", "filters": {"range": "today", "number_list": ["+971501234567"]}})
    assert resp.status_code == 201
    (template,) = db.scalars(select(ReportTemplate)).all()
    assert "number_list" not in template.filters and template.filters.get("range") == "today"


TEXT = {"caller_name": "Sam Lee", "caller_company": "Globex", "caller_reference": "INV-10"}


def test_template_never_saves_text_filters(owner_client, db):
    """Ruling 1: not on create or change, so nothing shares, clones or outlives them."""
    resp = owner_client.post("/api/reports/templates", headers=CSRF, json={
        "name": "T", "report_key": "call_detail", "filters": {"range": "today", **TEXT}})
    assert resp.status_code == 201
    tid = resp.json()["id"]
    assert owner_client.patch(f"/api/reports/templates/{tid}", headers=CSRF, json={
        "version": resp.json()["version"], "filters": {"range": "today", **TEXT}}).status_code == 200
    (template,) = db.scalars(select(ReportTemplate)).all()
    db.refresh(template)
    assert not set(TEXT) & set(template.filters) and "Sam" not in str(template.filters)


def test_an_all_organisations_save_drops_the_list_rather_than_refusing(super_admin_client, db):
    resp = super_admin_client.post("/api/reports/templates", headers=CSRF, json={
        "name": "T", "report_key": "call_detail", "filters": {"range": "today", "number_list": ["+971501234567"]}})
    assert resp.status_code == 201


def test_a_template_of_a_report_the_saver_cannot_run_is_refused(app, db, tenant):
    builder = custom_role(db, tenant, "Report builder", Cap.REPORTS_VIEW, Cap.REPORTS_BUILD)
    client = authenticate(TestClient(app), make_member(db, tenant, "builder@test.com", builder))
    resp = client.post("/api/reports/templates", headers=CSRF, json={
        "name": "T", "report_key": "top_callers", "filters": {"range": "today"}})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")


# --- Project 4, Task 6: the caller reports, audited, and every new report downloads
NEW_REPORTS = ("period_summary", "peak_hours", "top_callers", "caller_history", "spam_and_blocked", "staff_dial_out")


def test_every_new_report_downloads_in_every_format(owner_client, db, tenant):
    make_call_log(db, tenant, caller_id="+971501234567", caller_name="=1+1", disposition=Disposition.blocked,
                  end_reason="blocked_hang_up", transfer_attempts=[{"department": None, "person": "=cmd", "style": "cold",
                  "outcome": "put_through", "notes_due": False, "dialled": "+971501234567", "contact": "<b>x</b>"}])
    make_call_log(db, tenant, caller_id="0501234567")
    numbers_ready(db)
    for key in NEW_REPORTS:
        limiter.reset()  # 4 downloads per report; Project 0 allows 10 a minute per person
        for fmt in ("csv", "xlsx", "pdf"):
            resp = owner_client.post(f"/api/reports/{key}/export", headers=CSRF, json={
                "filters": {**DAY, "caller_number": "+971501234567"}, "format": fmt})
            assert resp.status_code == 200, (key, fmt)
        xlsx = load_workbook(io.BytesIO(owner_client.post(f"/api/reports/{key}/export", headers=CSRF, json={
            "filters": {**DAY, "caller_number": "+971501234567"}, "format": "xlsx"}).content))
        assert not [c for ws in xlsx for row in ws.iter_rows() for c in row if c.data_type == "f"], key


def test_caller_history_view_audited_with_caller_ref_only(owner_client, db, tenant, calls):
    numbers_ready(db)
    assert run(owner_client, "caller_history", filters={**DAY, "caller_number": "+1 555 000 1111"}).status_code == 200
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.caller_history_viewed")).all()
    assert event.details == {"caller_ref": caller_data.caller_ref(tenant.id, "+15550001111")}
    resp = run(owner_client, "caller_history", filters=DAY)
    assert (resp.status_code, resp.json()["detail"]) == (422, "Enter the caller's phone number.")
    run(owner_client, "top_callers")
    (top,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
    assert set(top.details) == {"rows", "filters"} and "5550001111" not in str(top.details)  # Ruling 2
    assert top.details["rows"] == 0  # two callers, one call each: no repeat callers


def test_other_reports_and_preparing_views_write_no_view_line(owner_client, db, calls):
    run(owner_client, "top_callers")  # still preparing: nothing was shown
    numbers_ready(db)
    run(owner_client, "call_detail")
    assert not db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%viewed"))).all()


def test_caller_history_export_and_template_run_audit_caller_ref(owner_client, db, tenant, calls):
    numbers_ready(db)
    ref = caller_data.caller_ref(tenant.id, "+15550001111")
    assert export(owner_client, "csv", caller_number="+1 555 000 1111").status_code == 200  # call_detail
    resp = owner_client.post("/api/reports/caller_history/export", headers=CSRF, json={
        "filters": {**DAY, "caller_number": "+1 555 000 1111"}, "format": "csv"})
    assert resp.status_code == 200
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()
    history = [e for e in lines if e.details["report"] == "caller_history"]
    assert history[0].details["caller_ref"] == ref and "5550001111" not in str(history[0].details)
    assert all("caller_ref" not in e.details for e in lines if e.details["report"] != "caller_history")


def test_a_prepared_caller_history_download_audits_its_caller_ref(owner_client, db, tenant, owner):
    from tests.report_helpers import make_ready_export

    asked = ReportRequest(filters=ReportFilters(caller_number="+1 555 000 1111"))
    job = make_ready_export(db, owner, tenant, report_key="caller_history", request_json=asked.model_dump_json())
    other = make_ready_export(db, owner, tenant)
    for j in (job, other):
        assert owner_client.get(f"/api/reports/exports/{j.public_id}/download").status_code == 200
    lines = {e.target_id: e.details for e in db.scalars(
        select(AuditEvent).where(AuditEvent.action == "reports.export_downloaded"))}
    assert lines[job.public_id]["caller_ref"] == caller_data.caller_ref(tenant.id, "+15550001111")
    assert "caller_ref" not in lines[other.public_id] and "5550001111" not in str(lines)


def test_a_queued_caller_history_download_audits_its_caller_ref(owner_client, db, tenant, calls, monkeypatch):
    from backend.services.reports import exports

    numbers_ready(db)
    monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
    resp = owner_client.post("/api/reports/caller_history/export", headers=CSRF, json={
        "filters": {**DAY, "caller_number": "+1 555 000 1111"}, "format": "csv"})
    assert resp.status_code == 202
    other = owner_client.post("/api/reports/call_detail/export", headers=CSRF, json={"filters": DAY, "format": "csv"})
    assert other.status_code == 202
    lines = {e.details["report"]: e.details for e in db.scalars(
        select(AuditEvent).where(AuditEvent.action == "reports.export_requested"))}
    assert lines["caller_history"]["caller_ref"] == caller_data.caller_ref(tenant.id, "+15550001111")
    assert "caller_ref" not in lines["call_detail"] and "5550001111" not in str(lines)


def test_a_stored_request_that_no_longer_reads_is_refused_cleanly(owner_client, db, tenant, owner):
    """Final review M1: a Caller history download whose stored request stopped validating is refused, not a 500."""
    from backend.services.reports import exports
    from tests.report_helpers import make_ready_export

    job = make_ready_export(db, owner, tenant, report_key="caller_history",
                            request_json='{"filters": {"range": "no such range"}}')
    resp = owner_client.get(f"/api/reports/exports/{job.public_id}/download")
    assert (resp.status_code, resp.json()["detail"]) == (410, exports.EXPIRED_MESSAGE)
    assert not db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.export_downloaded")).all()


async def _through_body_limit(method: str, headers: list[tuple[bytes, bytes]]) -> tuple[int, bool]:
    from backend.middleware.body_limit import BodyLimit

    reached, sent = [], []

    async def app(scope, receive, send):
        reached.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)
    scope = {"type": "http", "method": method, "path": "/api/reports/call_detail", "headers": headers}
    await BodyLimit(app)(scope, receive, send)
    return sent[0]["status"], bool(reached)


async def test_a_length_with_chunked_encoding_is_refused():
    """Final review I2: under h11 the chunked body wins over Content-Length, so any transfer-encoding is 411."""
    both = [(b"content-length", b"10"), (b"transfer-encoding", b"chunked")]
    assert await _through_body_limit("POST", both) == (411, False)
    assert await _through_body_limit("POST", [(b"Transfer-Encoding", b"chunked"), (b"Content-Length", b"10")]) == (
        411, False)
    assert await _through_body_limit("POST", []) == (200, True)  # no body at all: not 411
    assert await _through_body_limit("PATCH", [(b"content-length", b"2000000")]) == (413, False)
    assert await _through_body_limit("PUT", [(b"content-length", b"10")]) == (200, True)
