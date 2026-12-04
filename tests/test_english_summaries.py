"""English call summaries (#54): the per-organisation switch, the languages stored on a call, the filter and the CSV."""
import csv
import io

from backend.config import settings
from tests.conftest import make_call_log

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}


def _ingest(client, tenant, n, **extra):
    return client.post("/internal/calls/ingest", params={"tenant_id": tenant.id}, headers=SECRET, json={
        "call_uuid": f"00000000-0000-4000-8000-{n:012d}", "caller_id": "+15550001111", "disposition": "completed",
        "started_at": "2026-10-23T10:00:00", **extra})


def test_setting_defaults_on_and_round_trips(admin_client, tenant):
    url = f"/api/tenants/{tenant.id}"
    assert admin_client.get(url).json()["english_summaries"] is True
    resp = admin_client.put(url, json={"english_summaries": False}, headers=H)
    assert resp.status_code == 200 and resp.json()["english_summaries"] is False
    assert admin_client.get(url).json()["english_summaries"] is False


def test_setting_needs_reception_capability(manager_client, tenant):
    url = f"/api/tenants/{tenant.id}"
    refused = manager_client.put(url, json={"noise_reduction": False}, headers=H)
    resp = manager_client.put(url, json={"english_summaries": False}, headers=H)
    assert refused.status_code == 403
    assert (resp.status_code, resp.json()) == (refused.status_code, refused.json())


def test_internal_config_carries_switch(admin_client, client, tenant):
    def config():
        return client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()

    assert config()["english_summaries"] is True
    admin_client.put(f"/api/tenants/{tenant.id}", json={"english_summaries": False}, headers=H)
    assert config()["english_summaries"] is False


def test_ingest_stores_languages(client, admin_client, tenant):
    assert _ingest(client, tenant, 1, languages=["ar", "en"]).status_code == 201
    item = admin_client.get("/api/call-logs").json()["items"][0]
    assert item["languages"] == ["ar", "en"]
    assert admin_client.get(f"/api/call-logs/{item['id']}").json()["languages"] == ["ar", "en"]


def test_ingest_drops_repeated_codes_keeping_order(client, admin_client, tenant):
    assert _ingest(client, tenant, 1, languages=["ar", "ar", "en"]).status_code == 201
    assert admin_client.get("/api/call-logs").json()["items"][0]["languages"] == ["ar", "en"]


def test_ingest_without_languages_still_works(client, admin_client, tenant):
    assert _ingest(client, tenant, 1).status_code == 201
    assert admin_client.get("/api/call-logs").json()["items"][0]["languages"] is None


def test_ingest_rejects_bad_codes(client, tenant):
    assert _ingest(client, tenant, 1, languages=["ara"]).status_code == 422
    assert _ingest(client, tenant, 2, languages=["ar", "en", "fr", "de", "es", "it"]).status_code == 422


def test_filter_by_language(admin_client, db, tenant):
    first = make_call_log(db, tenant, languages=["ar"])
    second = make_call_log(db, tenant, languages=["en", "ar"])
    make_call_log(db, tenant, languages=["en"])
    make_call_log(db, tenant)
    body = admin_client.get("/api/call-logs?language=ar").json()
    assert {i["id"] for i in body["items"]} == {first.id, second.id}


def test_filter_rejects_bad_language(admin_client):
    assert admin_client.get("/api/call-logs?language=xx'--").status_code == 422


def test_csv_has_languages_column(admin_client, db, tenant):
    make_call_log(db, tenant, languages=["en", "ar"])
    rows = list(csv.DictReader(io.StringIO(admin_client.get("/api/call-logs/export").text)))
    assert "languages" in rows[0] and rows[0]["languages"] == "en ar"


def test_opted_out_caller_keeps_no_language(client, admin_client, db, tenant):
    from backend.models import CallerOptOut
    from backend.services import caller_data

    number = caller_data.e164("+15550001111", tenant.country_code)
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, number)))
    db.commit()
    assert _ingest(client, tenant, 1, languages=["ar"]).status_code == 201
    assert admin_client.get("/api/call-logs?language=ar").json()["total"] == 0
    assert admin_client.get("/api/call-logs").json()["items"][0]["languages"] is None


def test_upgrading_adds_the_switch_and_languages(engine, tenant):
    from sqlalchemy import text

    from backend.database import run_migrations

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN english_summaries"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN languages"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT english_summaries FROM tenants WHERE id = :id"), {"id": tenant.id}).scalar() == 1
        assert "languages" in {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
