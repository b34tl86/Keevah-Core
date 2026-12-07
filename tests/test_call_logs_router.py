import csv
import io
from datetime import datetime

import pytest

from backend.models import Disposition, Speaker, Transcript
from backend.services.csv_export import csv_safe
from tests.conftest import make_call_log, make_tenant


def test_requires_authentication(client):
    assert client.get("/api/call-logs").status_code == 401


def test_admin_lists_only_own_tenant_logs(admin_client, db, tenant):
    own = make_call_log(db, tenant)
    make_call_log(db, make_tenant(db, "Other", "other"), caller_name="Outsider")
    body = admin_client.get("/api/call-logs").json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [own.id]
    assert body["page"] == 1 and body["page_size"] == 25


def test_list_items_carry_the_callback_number(admin_client, db, tenant):
    with_number = make_call_log(db, tenant, callback_number="+971501234567", started_at=datetime(2026, 10, 21, 9, 0))
    without = make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 0))
    items = {i["id"]: i for i in admin_client.get("/api/call-logs").json()["items"]}
    assert items[with_number.id]["callback_number"] == "+971501234567"
    assert items[without.id]["callback_number"] is None


def test_viewer_can_list_logs(viewer_client, db, tenant):
    make_call_log(db, tenant)
    resp = viewer_client.get("/api/call-logs")
    assert resp.status_code == 200
    assert resp.json()["total"] == 1


def test_super_admin_sees_all_tenants_logs(super_admin_client, db, tenant):  # Review Focus #4
    make_call_log(db, tenant)
    other = make_tenant(db, "Other", "other")
    make_call_log(db, other)
    assert super_admin_client.get("/api/call-logs").json()["total"] == 2
    assert super_admin_client.get(f"/api/call-logs?tenant_id={other.id}").json()["total"] == 1


def test_search_by_caller_name_is_partial_and_case_insensitive(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="John Smith")
    make_call_log(db, tenant, caller_name="Mary Jones")
    items = admin_client.get("/api/call-logs?caller_name=joHN").json()["items"]
    assert [i["caller_name"] for i in items] == ["John Smith"]


def test_free_text_search_matches_company_and_reference(admin_client, db, tenant):
    make_call_log(db, tenant, caller_company="Initech", reference_number="TCK-77")
    make_call_log(db, tenant, caller_company="Globex", reference_number="INV-1")
    assert admin_client.get("/api/call-logs?q=initech").json()["total"] == 1
    assert admin_client.get("/api/call-logs?q=TCK-77").json()["total"] == 1


def test_a_number_copied_from_the_screen_finds_the_call(admin_client, db, tenant):
    make_call_log(db, tenant, caller_id="+971505550101", caller_name="Ali")
    make_call_log(db, tenant, caller_id="0505550101", caller_name="Omar")
    make_call_log(db, tenant, caller_id="+15550001111", caller_name="Zed")
    for param in ("q", "caller_id"):
        found = admin_client.get("/api/call-logs", params={param: "+971 50 555 0101"}).json()["items"]
        assert [i["caller_name"] for i in found] == ["Ali"]
        found = admin_client.get("/api/call-logs", params={param: "050-555-0101"}).json()["items"]
        assert [i["caller_name"] for i in found] == ["Omar"]
        found = admin_client.get("/api/call-logs", params={param: "(050) 555 0101"}).json()["items"]
        assert [i["caller_name"] for i in found] == ["Omar"]


def test_a_word_search_is_unchanged_by_the_number_tidying(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="John Smith", reference_number="TCK-77")
    make_call_log(db, tenant, caller_name="Mary Jones", reference_number="INV-1")
    assert admin_client.get("/api/call-logs?q=john smith").json()["total"] == 1
    assert admin_client.get("/api/call-logs?q=TCK-77").json()["total"] == 1
    assert admin_client.get("/api/call-logs?q=1-1").json()["total"] == 0


def test_search_wildcards_are_literal(admin_client, db, tenant):
    make_call_log(db, tenant, reference_number="100%")
    make_call_log(db, tenant, reference_number="1000")
    assert admin_client.get("/api/call-logs?reference_number=100%25").json()["total"] == 1


def test_date_range_and_disposition_filters(admin_client, db, tenant):
    make_call_log(db, tenant, started_at=datetime(2026, 10, 1, 8), disposition=Disposition.voicemail)
    make_call_log(db, tenant, started_at=datetime(2026, 10, 15, 23, 59))
    make_call_log(db, tenant, started_at=datetime(2026, 10, 16, 0, 1))
    assert admin_client.get("/api/call-logs?date_from=2026-10-10&date_to=2026-10-15").json()["total"] == 1
    assert admin_client.get("/api/call-logs?disposition=voicemail").json()["total"] == 1


def test_pagination_newest_first(admin_client, db, tenant):
    make_call_log(db, tenant, started_at=datetime(2026, 10, 1))
    newest = make_call_log(db, tenant, started_at=datetime(2026, 10, 2))
    body = admin_client.get("/api/call-logs?page_size=1").json()
    assert body["total"] == 2
    assert [i["id"] for i in body["items"]] == [newest.id]
    assert admin_client.get("/api/call-logs?page_size=500").status_code == 422


def test_detail_includes_ordered_transcripts_and_summary(viewer_client, db, tenant):
    log = make_call_log(db, tenant, action_items=["Email invoice copy"])
    db.add_all([
        Transcript(call_log_id=log.id, speaker=Speaker.caller, text="Second", timestamp_ms=900),
        Transcript(call_log_id=log.id, speaker=Speaker.ai, text="First", timestamp_ms=0),
    ])
    db.commit()
    body = viewer_client.get(f"/api/call-logs/{log.id}").json()
    assert [t["text"] for t in body["transcripts"]] == ["First", "Second"]
    assert body["ai_summary"] == "Asked about an invoice."
    assert body["action_items"] == ["Email invoice copy"]


def test_detail_includes_the_receptionist_name(viewer_client, db, tenant):
    log = make_call_log(db, tenant)
    assert viewer_client.get(f"/api/call-logs/{log.id}").json()["receptionist_name"] is None
    tenant.receptionist_name = "Keeva"
    db.commit()
    assert viewer_client.get(f"/api/call-logs/{log.id}").json()["receptionist_name"] == "Keeva"


def test_admin_cannot_read_other_tenant_log(admin_client, db):
    foreign = make_call_log(db, make_tenant(db, "Other", "other"))
    assert admin_client.get(f"/api/call-logs/{foreign.id}").status_code == 404


def test_viewer_cannot_export(viewer_client):  # Review Focus #3
    assert viewer_client.get("/api/call-logs/export").status_code == 403


def test_admin_export_csv_escapes_formulas(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="=HYPERLINK(\"http://evil\")", caller_company="Acme")
    resp = admin_client.get("/api/call-logs/export")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert len(rows) == 1
    assert rows[0]["caller_name"].startswith("'=")
    assert rows[0]["caller_company"] == "Acme"


@pytest.mark.parametrize("value", [
    "=1+1", "+44 20", "-2", "@SUM(A1)", "\t=1", "\r=1",
    " =HYPERLINK(\"http://evil\")", "  +1", "　=1", " @x", "\n-1",  # behind whitespace
    "＝1+1", "＋1", "－1", "＠SUM(A1)", " ＝1",  # the full-width forms some spreadsheets read as formulas too
])
def test_csv_safe_neutralises_formulas_even_behind_whitespace(value):
    assert csv_safe(value) == "'" + value


@pytest.mark.parametrize("value", ["Acme", "  Acme", "0501234567", "a=b", "John - sales", "", "1 + 1"])
def test_csv_safe_leaves_ordinary_text_alone(value):
    assert csv_safe(value) == value


def test_export_says_which_calls_were_test_calls(admin_client, db, tenant):
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 30))
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 10, 30), is_test=True)
    rows = list(csv.DictReader(io.StringIO(admin_client.get("/api/call-logs/export").text)))
    assert [(row["started_at"], row["test_call"]) for row in rows] == [
        ("2026-10-20 10:30:00", "yes"), ("2026-10-20 09:30:00", "")]
