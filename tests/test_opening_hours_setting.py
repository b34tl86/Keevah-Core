"""Per-organisation time zone and opening hours, through the API to the call."""
from datetime import UTC, datetime

import pytest

from backend.models import AuditEvent

H = {"X-CSRF-Token": "test-csrf-token"}
INTERNAL = {"X-Internal-Secret": "test-internal-secret-123"}
WEEK = {d: [["09:00", "18:00"]] for d in ("sun", "mon", "tue", "wed", "thu")}


def test_defaults_are_utc_and_always_open(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert body["time_zone"] == "UTC" and body["opening_hours"] is None


def test_admins_set_time_zone_and_hours_and_it_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"time_zone": "Asia/Dubai", "opening_hours": WEEK},
                            headers=H)
    assert resp.status_code == 200
    assert resp.json()["time_zone"] == "Asia/Dubai" and resp.json()["opening_hours"]["sun"] == [["09:00", "18:00"]]
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"]["time_zone"] == ["UTC", "Asia/Dubai"]


def test_clearing_the_hours_means_always_open_again(admin_client, db, tenant):
    tenant.opening_hours = WEEK
    db.commit()
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"opening_hours": None}, headers=H)
    assert resp.status_code == 200 and resp.json()["opening_hours"] is None


@pytest.mark.parametrize("body", [
    {"time_zone": "Mars/Olympus"},
    {"time_zone": ""},
    {"opening_hours": {"monday": [["09:00", "18:00"]]}},           # day names are mon..sun
    {"opening_hours": {"mon": [["9am", "6pm"]]}},                   # HH:MM, 24-hour
    {"opening_hours": {"mon": [["18:00", "09:00"]]}},               # must open before it closes
    {"opening_hours": {"mon": [["09:00", "13:00"], ["12:00", "18:00"]]}},  # no overlaps
    {"opening_hours": {"mon": [["01:00", "02:00"], ["03:00", "04:00"], ["05:00", "06:00"], ["07:00", "08:00"]]}},
])
def test_invalid_time_zones_and_hours_are_refused(admin_client, tenant, body):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json=body, headers=H).status_code == 422


def test_the_telephony_service_gets_both(client, db, tenant):
    tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEK
    db.commit()
    config = client.get(f"/internal/config/{tenant.id}", headers=INTERNAL).json()
    assert config["time_zone"] == "Asia/Dubai" and config["opening_hours"] == WEEK


def _bridge_at(monkeypatch, iso: str, **config_overrides):
    import telephony.hours
    from telephony.server import build_service

    monkeypatch.setattr(telephony.hours, "_now", lambda: datetime.fromisoformat(iso).replace(tzinfo=UTC))
    config = {"tenant_id": 1, "tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "ai_fallback_extension": "100", "press_zero_enabled": True,
              "department_extensions": {"billing": "1001"}, "time_zone": "Asia/Dubai", "opening_hours": WEEK,
              **config_overrides}
    return build_service().bridge_factory(config)


def _tools(bridge) -> set[str]:
    return {d["name"] for d in bridge.tools[0]["function_declarations"]}


def test_during_opening_hours_calls_can_be_transferred_and_the_ai_knows_the_time(monkeypatch):
    bridge = _bridge_at(monkeypatch, "2026-10-25T05:30")  # Sunday 09:30 in Dubai
    assert "request_warm_transfer" in _tools(bridge)
    assert "Sunday 25 October 2026, 09:30" in bridge.system_instruction
    assert "closed" not in bridge.system_instruction
    assert "press 0" in bridge.system_instruction  # staff are in, so the fallback extension is a person


def test_after_hours_the_ai_takes_a_message_instead_of_ringing_an_empty_office(monkeypatch):
    bridge = _bridge_at(monkeypatch, "2026-10-23T18:00")  # Friday 22:00 in Dubai
    assert "request_warm_transfer" not in _tools(bridge)
    assert "closed right now" in bridge.system_instruction and "Sunday at 09:00" in bridge.system_instruction
    assert "press 0" not in bridge.system_instruction  # it would contradict "nobody can take a call"


def test_without_hours_calls_behave_as_before(monkeypatch):
    bridge = _bridge_at(monkeypatch, "2026-10-23T18:00", opening_hours=None)
    assert "request_warm_transfer" in _tools(bridge)


def test_knowledge_flag_adds_the_tool_and_the_sales_offer_by_hours(monkeypatch):
    sales = {"department_extensions": {"Sales": "1001"}, "has_knowledge": True}
    open_ = _bridge_at(monkeypatch, "2026-10-25T05:30", **sales)
    assert "search_knowledge" in _tools(open_) and "offer to put them through to Sales" in open_.system_instruction
    closed = _bridge_at(monkeypatch, "2026-10-23T18:00", **sales)
    assert "search_knowledge" in _tools(closed)
    assert "offer to take a message" in closed.system_instruction
    plain = _bridge_at(monkeypatch, "2026-10-25T05:30", department_extensions={"Sales": "1001"})
    assert "search_knowledge" not in _tools(plain) and "search_knowledge" not in plain.system_instruction
