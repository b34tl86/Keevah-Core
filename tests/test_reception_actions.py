"""The reception view (#64, phase 2): what is known about a caller on a live call, and sending a call on to a
department or person the organisation keeps."""
from datetime import timedelta

import pytest

from backend.database import utcnow
from backend.models import AuditEvent, CallLog, Contact, Disposition
from backend.services import telephony_control
from backend.services.live_calls import registry

H = {"X-CSRF-Token": "test-csrf-token"}
LIVE = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"
NUMBER = "+971501234567"


@pytest.fixture
def live(db, tenant):
    tenant.allow_live_transfer = True
    tenant.ai_fallback_extension = "100"
    tenant.department_extensions = {"sales": "201", "support": "202"}
    tenant.staff_directory = [{"name": "Sam Lee", "extension": "305", "department": "sales"}]
    db.commit()
    registry.clear()
    registry.upsert(LIVE, tenant.id, caller_id="0501234567", status="in_progress")
    yield
    registry.clear()


@pytest.fixture
def telephony(monkeypatch):
    calls, answer = [], {"result": "put_through"}

    async def put_through(call_uuid, extension, *, by, reason, ring_seconds):
        calls.append((call_uuid, extension, by, reason))
        return answer["result"]

    monkeypatch.setattr(telephony_control, "put_through", put_through)
    return calls, answer


def _call(db, tenant, *, days_ago=1, disposition=Disposition.completed, returned=False, number=NUMBER, **extra):
    db.add(CallLog(tenant_id=tenant.id, caller_id=number, caller_e164=number, disposition=disposition,
                   started_at=utcnow() - timedelta(days=days_ago),
                   returned_at=utcnow() if returned else None, **extra))
    db.commit()


# ------------------------------------------------------------------ who is calling


def test_a_stranger_has_no_history(admin_client, live):
    entry = admin_client.get("/api/live-calls/context").json()[LIVE]
    assert entry == {"contact_name": None, "contact_company": None, "calls_this_week": 0, "open_messages": 0}


def test_calls_this_week_and_open_messages(admin_client, db, tenant, live):
    _call(db, tenant, days_ago=1)
    _call(db, tenant, days_ago=3, disposition=Disposition.voicemail)
    _call(db, tenant, days_ago=2, disposition=Disposition.voicemail, returned=True)
    _call(db, tenant, days_ago=9)  # last week: not counted
    _call(db, tenant, days_ago=1, number="+971509999999")  # someone else
    _call(db, tenant, days_ago=1, is_test=True)
    entry = admin_client.get("/api/live-calls/context").json()[LIVE]
    assert entry["calls_this_week"] == 3 and entry["open_messages"] == 1


def test_the_call_itself_is_not_counted(admin_client, db, tenant, live):
    _call(db, tenant, days_ago=0, call_uuid=LIVE)
    assert admin_client.get("/api/live-calls/context").json()[LIVE]["calls_this_week"] == 0


def test_a_saved_contact_is_named(admin_client, db, tenant, live):
    db.add(Contact(tenant_id=tenant.id, name="Ahmed at Emaar", number=NUMBER))
    db.commit()
    assert admin_client.get("/api/live-calls/context").json()[LIVE]["contact_name"] == "Ahmed at Emaar"


def test_a_saved_contacts_company_comes_with_the_name(admin_client, db, tenant, live):
    db.add(Contact(tenant_id=tenant.id, name="Johann Weber", number=NUMBER, company="Weber GmbH"))
    db.commit()
    entry = admin_client.get("/api/live-calls/context").json()[LIVE]
    assert (entry["contact_name"], entry["contact_company"]) == ("Johann Weber", "Weber GmbH")


def test_a_caller_who_opted_out_has_no_company_on_the_context(admin_client, db, tenant, live):
    from backend.models import CallerOptOut
    from backend.services import caller_data
    db.add(Contact(tenant_id=tenant.id, name="Johann Weber", number=NUMBER, company="Weber GmbH"))
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, NUMBER)))
    db.commit()
    assert admin_client.get("/api/live-calls/context").json()[LIVE]["contact_company"] is None


def test_a_withheld_number_has_nothing_to_look_up(admin_client, tenant, live):
    registry.upsert(LIVE, tenant.id, caller_id="anonymous")
    assert admin_client.get("/api/live-calls/context").json()[LIVE] == {
        "contact_name": None, "contact_company": None, "calls_this_week": None, "open_messages": None}


def test_another_organisations_calls_are_not_listed(admin_client, live):
    registry.upsert("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f99", 999, caller_id=NUMBER, status="in_progress")
    assert list(admin_client.get("/api/live-calls/context").json()) == [LIVE]


# ------------------------------------------------------------------ sending a call on


def test_the_options_list_where_a_call_can_go(admin_client, live):
    options = admin_client.get("/api/live-calls/options").json()
    assert options["destinations"] == [
        {"name": "sales", "extension": "201", "kind": "department"},
        {"name": "support", "extension": "202", "kind": "department"},
        {"name": "Sam Lee", "extension": "305", "kind": "person"}]


def test_nowhere_to_send_it_when_live_transfer_is_off(admin_client, db, tenant, live):
    tenant.allow_live_transfer = False
    db.commit()
    assert admin_client.get("/api/live-calls/options").json()["destinations"] == []


@pytest.mark.parametrize("extension", ["201", "305"])
def test_an_admin_sends_a_call_to_a_kept_extension(admin_client, db, live, telephony, extension):
    calls, _ = telephony
    resp = admin_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": extension}, headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "put_through", "extension": extension}
    assert calls[0][:2] == (LIVE, extension) and calls[0][3] == "sent"
    event = db.query(AuditEvent).filter_by(action="live_call.sent_on").one()
    assert event.outcome == "success" and event.details["extension"] == extension


@pytest.mark.parametrize("extension", ["999", "201;Hangup", "", "0501234567", "100"])  # 100: the fallback has its own button
def test_any_other_number_is_refused(admin_client, live, telephony, extension):
    calls, _ = telephony
    resp = admin_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": extension}, headers=H)
    assert resp.status_code == 422 and calls == []


def test_nobody_answering_is_a_result_and_frees_the_call(admin_client, live, telephony):
    _, answer = telephony
    answer["result"] = "no_answer"
    resp = admin_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": "201"}, headers=H)
    assert resp.status_code == 200 and resp.json()["result"] == "no_answer"
    assert "taken_by" not in registry.active(None)[0]


def test_off_for_the_organisation(admin_client, db, tenant, live, telephony):
    tenant.allow_live_transfer = False
    db.commit()
    resp = admin_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": "201"}, headers=H)
    assert resp.status_code == 409


def test_one_person_at_a_time(admin_client, live, telephony):
    registry.claim(LIVE, "Dana")
    resp = admin_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": "201"}, headers=H)
    assert resp.status_code == 409 and "Dana" in resp.json()["detail"]


def test_an_ended_call(admin_client, live, telephony):
    resp = admin_client.post("/api/live-calls/4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f62/send-on",
                             json={"extension": "201"}, headers=H)
    assert resp.status_code == 404


def test_staff_who_may_only_look_cant(viewer_client, live, telephony):
    resp = viewer_client.post(f"/api/live-calls/{LIVE}/send-on", json={"extension": "201"}, headers=H)
    assert resp.status_code == 403
