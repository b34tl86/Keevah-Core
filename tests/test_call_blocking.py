"""Spam and robocall blocking (issue #35): the lists, screening a call before the AI answers, likely spam, and usage."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, CallBlockEntry, CallLog, CallTally, Contact, Disposition
from backend.services import ai_notice, call_blocking, usage
from backend.services.call_blocking import is_blocked, number_key, same_number
from tests.conftest import authenticate, make_call_log, make_member

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
CSRF = {"X-CSRF-Token": "test-csrf-token"}
UUID = "6a1c2b3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
SPAMMER = "+44 7700 900123"


def block(db, tenant, number=SPAMMER, *, kind="number", list_name="block", tenant_id=...):
    key, label = call_blocking.parse_entry(number, kind)
    entry = CallBlockEntry(tenant_id=tenant.id if tenant_id is ... else tenant_id, list=list_name, kind=kind,
                           value=key, label=label)
    db.add(entry)
    db.commit()
    return entry


def screen(client, tenant, caller_id=SPAMMER, call_uuid=UUID):
    return client.post("/internal/calls/screen", headers=SECRET,
                       json={"tenant_id": tenant.id, "call_uuid": call_uuid, "caller_id": caller_id,
                             "caller_name": "Spam Co"})


# ------------------------------------------------------------------ numbers


@pytest.mark.parametrize(("raw", "key"), [
    ("+44 7700 900123", "447700900123"), ("0044-7700-900123", "447700900123"), ("050 123 4567", "0501234567"),
    ('"Spam" <sip:+447700900123@pbx.local>', "447700900123"), ("anonymous", ""), ("", ""),
])
def test_numbers_are_compared_as_digits(raw, key):
    assert number_key(raw) == key


def test_a_local_number_is_the_same_as_its_international_form():
    assert same_number("0501234567", "971501234567")
    assert same_number("971501234567", "0501234567")
    assert not same_number("0501234567", "971501234568")
    assert not same_number("0123", "9710123")  # too few digits to say
    assert not same_number("", "")


def test_typed_entries_are_checked():
    assert call_blocking.parse_entry(" +234  801 ", "prefix") == ("234801", "+234 801")
    for bad, kind in (("call me", "number"), ("12", "number"), ("+1", "prefix"), ("1" * 16, "number")):
        with pytest.raises(Exception) as caught:
            call_blocking.parse_entry(bad, kind)
        assert caught.value.status_code == 422


# ------------------------------------------------------------------ who is blocked


def test_is_blocked_by_number_prefix_and_the_platform_list(db, tenant):
    assert not is_blocked(db, tenant.id, SPAMMER)
    block(db, tenant)
    assert is_blocked(db, tenant.id, "+447700900123")
    assert is_blocked(db, tenant.id, "PJSIP/447700900123-0001")
    block(db, tenant, "+234", kind="prefix")
    assert is_blocked(db, tenant.id, "00234 801 555 0000")
    block(db, tenant, "+882", kind="prefix", tenant_id=None)  # every organisation's
    assert is_blocked(db, tenant.id, "+882 1234 5678")
    assert not is_blocked(db, tenant.id, "+15550001111")
    assert not is_blocked(db, tenant.id, "")
    assert not is_blocked(db, 999, SPAMMER)


def test_a_local_entry_blocks_the_number_in_international_form(db, tenant):
    block(db, tenant, "050 999 8888")
    assert is_blocked(db, tenant.id, "+971 50 999 8888")


def test_staff_contacts_and_the_allow_list_are_never_blocked(db, tenant):
    block(db, tenant, "+971", kind="prefix")  # everyone in the UAE
    tenant.staff_directory = [{"name": "Sara", "extension": "971501112222", "department": None}]
    db.add(Contact(tenant_id=tenant.id, name="Ahmed", number="+971503334444"))
    db.commit()
    block(db, tenant, "+971 50 555", kind="prefix", list_name="allow")
    assert is_blocked(db, tenant.id, "+971509990000")
    assert not is_blocked(db, tenant.id, "+971501112222")  # staff
    assert not is_blocked(db, tenant.id, "+971 50 333 4444")  # a contact
    assert not is_blocked(db, tenant.id, "+971505550001")  # the allow list


# ------------------------------------------------------------------ screening a call


def test_a_blocked_call_is_logged_counted_apart_and_never_usage(client, db, tenant):
    entry = block(db, tenant)
    resp = screen(client, tenant)
    assert resp.status_code == 200
    assert resp.json() == {"blocked": True, "action": "hang_up"}
    call = db.scalar(select(CallLog).where(CallLog.call_uuid == UUID))
    assert call.disposition == Disposition.blocked and call.end_reason == "blocked_hang_up"
    assert call.caller_id == SPAMMER and call.caller_id_name == "Spam Co" and call.duration_seconds == 0
    db.refresh(entry)
    assert entry.blocked_calls == 1 and entry.last_blocked_at is not None
    tally = db.scalar(select(CallTally).where(CallTally.tenant_id == tenant.id))
    assert (tally.blocked, tally.calls, tally.rounded_minutes) == (1, 0, 0)
    month = usage.monthly(db, tenant.id)[0]
    assert (month.calls, month.minutes, month.blocked) == (0, 0, 1)
    assert screen(client, tenant).json()["blocked"] is True  # asked again for the same call: logged once
    assert db.query(CallLog).filter(CallLog.call_uuid == UUID).count() == 1


def test_a_caller_who_isnt_blocked_goes_ahead_and_nothing_is_logged(client, db, tenant):
    assert screen(client, tenant, "+15550001111").json() == {"blocked": False}
    assert db.query(CallLog).count() == 0


def test_screening_needs_the_internal_secret(client, tenant):
    assert client.post("/internal/calls/screen", json={"tenant_id": tenant.id, "call_uuid": UUID}).status_code == 403


def test_blocked_callers_can_go_to_the_fallback_extension(client, db, tenant):
    block(db, tenant)
    tenant.call_blocking = {"action": "fallback"}
    db.commit()
    assert screen(client, tenant).json() == {"blocked": True, "action": "fallback", "fallback_extension": "100"}
    tenant.ai_fallback_extension = ""
    db.commit()
    assert screen(client, tenant, call_uuid=UUID[:-1] + "e").json()["action"] == "hang_up"  # nowhere to send them


def test_blocked_callers_hear_the_message_once_it_is_recorded(client, db, tenant, monkeypatch):
    block(db, tenant)
    tenant.call_blocking = {"action": "message", "message": "Sorry, {organisation} isn't taking this call."}
    db.commit()
    recorded = []

    async def record(text, voice, model):
        recorded.append(text)

    monkeypatch.setattr(ai_notice, "ensure_audio", record)
    first = screen(client, tenant).json()
    assert first == {"blocked": True, "action": "hang_up"}  # not recorded yet: hung up on, and recorded now
    assert recorded == ["Sorry, Test Corp isn't taking this call."]
    notice = call_blocking.message_notice(tenant, "live-model")
    monkeypatch.setattr(ai_notice, "audio_ready", lambda key: True)
    second = screen(client, tenant, call_uuid=UUID[:-1] + "e").json()
    assert second["action"] == "message" and len(second["message_key"]) == 64
    assert notice.text == "Sorry, Test Corp isn't taking this call."


def test_the_message_is_among_the_recordings_kept(db, tenant):
    tenant.call_blocking = {"action": "message"}
    db.commit()
    assert "Sorry, Test Corp can't take your call. Goodbye." in [n.text for n in ai_notice.wanted(db)]


def test_a_blocked_call_is_not_a_call_on_the_dashboard(client, db, tenant, admin_client):
    block(db, tenant)
    screen(client, tenant)
    assert admin_client.get("/api/metrics").json()["calls_today"] == 0


def test_the_telephony_service_cant_log_a_blocked_call_itself(client, tenant):
    resp = client.post("/internal/calls/ingest", params={"tenant_id": tenant.id}, headers=SECRET, json={
        "caller_id": SPAMMER, "disposition": "blocked", "started_at": "2026-10-23T10:00:00"})
    assert resp.status_code == 422


# ------------------------------------------------------------------ likely spam


def _ingest(client, tenant, n, *, seconds=5, caller=SPAMMER, said=False, start=datetime(2026, 10, 23, 10, 0)):
    transcripts = [{"speaker": "caller", "text": "Hello?", "timestamp_ms": 100}] if said else []
    resp = client.post("/internal/calls/ingest", params={"tenant_id": tenant.id}, headers=SECRET, json={
        "call_uuid": f"00000000-0000-4000-8000-{n:012d}", "caller_id": caller, "disposition": "abandoned",
        "duration_seconds": seconds, "started_at": (start + timedelta(minutes=n)).isoformat(),
        "transcripts": transcripts})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_very_short_repeat_calls_are_likely_spam(client, tenant):
    assert _ingest(client, tenant, 1, said=True)["spam_reason"] is None
    assert _ingest(client, tenant, 30, said=True)["spam_reason"] is None
    assert _ingest(client, tenant, 60, said=True)["spam_reason"] == "short_repeat"


def test_many_calls_in_an_hour_are_likely_spam(client, tenant):
    reasons = [_ingest(client, tenant, n, seconds=60, said=True)["spam_reason"] for n in range(5)]
    assert reasons == [None, None, None, None, "many_calls"]


def test_a_caller_who_says_nothing_is_likely_spam(client, tenant):
    assert _ingest(client, tenant, 1, seconds=20)["spam_reason"] == "no_speech"
    assert _ingest(client, tenant, 2, seconds=20, caller="+15550002222", said=True)["spam_reason"] is None
    assert _ingest(client, tenant, 3, seconds=3, caller="+15550003333")["spam_reason"] is None  # hung up at once


def test_auto_block_is_off_until_turned_on(client, db, tenant):
    for n in range(3):
        _ingest(client, tenant, n * 20, said=True)
    assert db.query(CallBlockEntry).count() == 0
    tenant.call_blocking = {"action": "hang_up", "auto_block": True}
    db.commit()
    assert _ingest(client, tenant, 100, said=True)["spam_reason"] == "short_repeat"
    entry = db.scalar(select(CallBlockEntry))
    assert (entry.source, entry.value, entry.list) == ("auto", "447700900123", "block")
    assert is_blocked(db, tenant.id, SPAMMER)
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "call_block.auto_added"))
    assert event.tenant_id == tenant.id and event.details["reason"] == "short_repeat"


def test_staff_are_never_flagged(client, db, tenant):
    tenant.staff_directory = [{"name": "Sara", "extension": "201", "department": None}]
    db.commit()
    for n in range(5):
        assert _ingest(client, tenant, n, caller="201")["spam_reason"] is None


def test_call_logs_filter_blocked_and_likely_spam(client, db, tenant, admin_client):
    make_call_log(db, tenant, call_uuid="00000000-0000-4000-8000-0000000000a1")
    make_call_log(db, tenant, call_uuid="00000000-0000-4000-8000-0000000000a2", spam_reason="no_speech")
    block(db, tenant)
    screen(client, tenant)
    blocked = admin_client.get("/api/call-logs", params={"disposition": "blocked"}).json()
    assert [c["disposition"] for c in blocked["items"]] == ["blocked"]
    spam = admin_client.get("/api/call-logs", params={"spam": "true"}).json()
    assert [c["spam_reason"] for c in spam["items"]] == ["no_speech"]


# ------------------------------------------------------------------ the dashboard


@pytest.fixture
def receptionist_client(app, db, tenant):
    return authenticate(TestClient(app), make_member(db, tenant, "desk@test.com", "receptionist"))


def test_receptionists_block_from_the_call_log_and_unblock_in_settings(receptionist_client, db, tenant):
    call = make_call_log(db, tenant, caller_id="+44 7700 900123")
    resp = receptionist_client.post(f"/api/call-logs/{call.id}/block", headers=CSRF, json={"note": "Robocall"})
    assert resp.status_code == 201, resp.text
    entry = resp.json()
    assert (entry["number"], entry["source"], entry["note"]) == ("+44 7700 900123", "call", "Robocall")
    assert is_blocked(db, tenant.id, SPAMMER)
    again = receptionist_client.post(f"/api/call-logs/{call.id}/block", headers=CSRF)
    assert again.status_code == 409
    listed = receptionist_client.get(f"/api/tenants/{tenant.id}/call-blocking").json()
    assert [e["number"] for e in listed["entries"]] == ["+44 7700 900123"]
    assert listed["settings"]["action"] == "hang_up" and listed["settings"]["has_fallback"] is True
    gone = receptionist_client.delete(f"/api/tenants/{tenant.id}/call-blocking/entries/{entry['id']}", headers=CSRF)
    assert gone.status_code == 204
    assert not is_blocked(db, tenant.id, SPAMMER)
    actions = [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))
               if e.action.startswith("call_block.")]
    assert actions == ["call_block.added", "call_block.removed"]
    assert receptionist_client.put(f"/api/tenants/{tenant.id}/call-blocking/settings", headers=CSRF,
                                   json={"action": "fallback"}).status_code == 403  # what callers hear: admins


def test_a_call_without_a_number_cant_be_blocked(admin_client, db, tenant):
    call = make_call_log(db, tenant, caller_id="anonymous")
    assert admin_client.post(f"/api/call-logs/{call.id}/block", headers=CSRF).status_code == 409


def test_adding_entries_explains_what_it_cant_do(admin_client, db, tenant):
    tenant.staff_directory = [{"name": "Sara", "extension": "201", "department": None}]
    db.commit()
    url = f"/api/tenants/{tenant.id}/call-blocking/entries"
    assert admin_client.post(url, headers=CSRF, json={"number": "201"}).status_code == 409  # staff
    assert admin_client.post(url, headers=CSRF, json={"number": "ring me"}).status_code == 422
    assert admin_client.post(url, headers=CSRF, json={"number": "+44 7700 900999", "list": "allow"}).status_code == 201
    taken = admin_client.post(url, headers=CSRF, json={"number": "0044 7700 900999"})
    assert taken.status_code == 409 and "allow list" in taken.json()["detail"][0]["msg"]
    assert admin_client.post(url, headers=CSRF, json={"number": "+234", "kind": "prefix"}).status_code == 201


def test_admins_choose_what_blocked_callers_get(admin_client, db, tenant, monkeypatch):
    recorded = []

    async def record(text, voice, model):
        recorded.append(text)

    monkeypatch.setattr(ai_notice, "ensure_audio", record)
    url = f"/api/tenants/{tenant.id}/call-blocking/settings"
    bad = admin_client.put(url, headers=CSRF, json={"action": "message", "message": "Hi {name}"})
    assert bad.status_code == 422
    resp = admin_client.put(url, headers=CSRF, json={"action": "message", "message": " We  can't take this call. ",
                                                      "auto_block": True})
    assert resp.status_code == 200
    assert resp.json()["message"] == "We can't take this call." and resp.json()["auto_block"] is True
    db.refresh(tenant)
    assert tenant.call_blocking == {"action": "message", "message": "We can't take this call.", "auto_block": True}
    assert recorded == ["We can't take this call."]
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "call_block.settings_changed"))
    assert event.details["before"]["action"] == "hang_up" and event.details["after"]["action"] == "message"


def test_super_admins_keep_the_platform_blocklist(super_admin_client, db, tenant):
    url = "/api/system/call-blocking/entries"
    assert super_admin_client.post(url, headers=CSRF, json={"number": "+882", "kind": "prefix"}).status_code == 201
    assert super_admin_client.post(url, headers=CSRF, json={"number": "+1 555", "list": "allow"}).status_code == 422
    entries = super_admin_client.get("/api/system/call-blocking").json()["entries"]
    assert [e["number"] for e in entries] == ["+882"]
    assert is_blocked(db, tenant.id, "+88212345678")
    org = super_admin_client.get(f"/api/tenants/{tenant.id}/call-blocking").json()
    assert org["entries"] == [] and org["platform_entries"] == 1
    assert super_admin_client.delete(f"{url}/{entries[0]['id']}", headers=CSRF).status_code == 204
    assert not is_blocked(db, tenant.id, "+88212345678")
    actions = {e.action: e.tenant_id for e in db.scalars(select(AuditEvent)) if e.action.startswith("call_block.")}
    assert actions == {"call_block.platform_added": None, "call_block.platform_removed": None}


def test_one_organisation_cant_remove_anothers_entry(admin_client, db, tenant):
    from tests.conftest import make_tenant

    other = make_tenant(db, "Other", "other")
    entry = block(db, other)
    resp = admin_client.delete(f"/api/tenants/{tenant.id}/call-blocking/entries/{entry.id}", headers=CSRF)
    assert resp.status_code == 404
    assert db.get(CallBlockEntry, entry.id) is not None


# ------------------------------------------------------------------ with returning callers (#41) and webhooks (#40)


def _named_call(client, tenant, n, caller="0501234567", name="Sara Khan", seconds=60):
    resp = client.post("/internal/calls/ingest", params={"tenant_id": tenant.id}, headers=SECRET, json={
        "call_uuid": f"00000000-0000-4000-9000-{n:012d}", "caller_id": caller, "caller_name": name,
        "disposition": "completed", "duration_seconds": seconds, "started_at": f"2026-10-23T1{n}:00:00",
        "transcripts": [{"speaker": "caller", "text": "Hi, it's Sara.", "timestamp_ms": 100}]})
    assert resp.status_code == 201, resp.text


def test_returning_callers_ask_the_real_blocklist(db, tenant):
    from backend.services import returning_callers

    assert not returning_callers.is_blocked(db, tenant.id, "+971501234567")
    block(db, tenant, "050 123 4567")
    assert returning_callers.is_blocked(db, tenant.id, "+971501234567")


def test_a_blocked_number_is_never_saved_or_counted_as_a_contact(client, db, tenant):
    block(db, tenant, "+971 50 123 4567")
    _named_call(client, tenant, 1)  # a call ingested anyway (from before the block, say)
    assert db.query(Contact).count() == 0


def test_an_auto_blocked_caller_isnt_saved_as_a_contact(client, db, tenant):
    tenant.call_blocking = {"action": "hang_up", "auto_block": True}
    db.commit()
    for n in range(3):
        _named_call(client, tenant, n, seconds=5)
    # The third short call auto-blocks the number before the contact is updated, so it isn't counted again.
    contact = db.query(Contact).one()
    assert contact.source == "call" and contact.times_called == 2
    assert is_blocked(db, tenant.id, "+971501234567")


def test_a_contact_saved_from_a_call_can_still_be_blocked(client, db, tenant, admin_client):
    _named_call(client, tenant, 1)
    contact = db.query(Contact).one()
    assert contact.source == "call"
    url = f"/api/tenants/{tenant.id}/call-blocking/entries"
    assert admin_client.post(url, headers=CSRF, json={"number": "050 123 4567"}).status_code == 201
    assert is_blocked(db, tenant.id, "+971501234567")
    db.add(Contact(tenant_id=tenant.id, name="Ahmed", number="+971502223333", source="dial_out"))
    db.commit()
    assert admin_client.post(url, headers=CSRF, json={"number": "050 222 3333"}).status_code == 409


def test_a_blocked_call_sends_no_webhooks(client, db, tenant):
    from backend.models import Webhook, WebhookDelivery
    from backend.services import webhooks

    db.add(Webhook(tenant_id=tenant.id, url="https://crm.example.com/hooks", events=list(webhooks.EVENTS),
                   secret="whsec_test-secret-value"))
    db.commit()
    block(db, tenant)
    assert screen(client, tenant).json()["blocked"] is True
    # Even if a live update came for it, a blocked call never sends call.started.
    client.post("/internal/calls/live", headers=SECRET, json={
        "call_uuid": UUID, "tenant_id": tenant.id, "caller_id": SPAMMER, "status": "in_progress"})
    call = db.scalar(select(CallLog).where(CallLog.call_uuid == UUID))
    webhooks.notify_call_stored(db, call)
    db.commit()
    assert db.query(WebhookDelivery).count() == 0
