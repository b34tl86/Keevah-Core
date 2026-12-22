"""How names are said (#68): the organisation's list, the spoken preview, and suggestions from calls."""
import pytest

from backend.models import AuditEvent, Contact, NameSound
from backend.services import voice_service
from tests.conftest import authenticate  # noqa: F401

H = {"X-CSRF-Token": "test-csrf-token"}


def _url(tenant, tail="/name-sounds"):
    return f"/api/tenants/{tenant.id}{tail}"


def test_the_name_sounds_list_is_replaced_and_logged(db, admin_client, tenant):
    r = admin_client.put(_url(tenant), json=[{"name": "Zoe", "say_as": "Zo-ee"}, {"name": "Johann", "say_as": "Yohann"}],
                         headers=H)
    assert r.status_code == 200, r.text
    assert admin_client.get(_url(tenant)).json() == [{"name": "Johann", "say_as": "Yohann"},
                                                     {"name": "Zoe", "say_as": "Zo-ee"}]
    admin_client.put(_url(tenant), json=[{"name": "Mohammed", "say_as": "Mo-hammed"}], headers=H)
    assert admin_client.get(_url(tenant)).json() == [{"name": "Mohammed", "say_as": "Mo-hammed"}]
    assert db.query(NameSound).filter_by(tenant_id=tenant.id).count() == 1
    db.expire_all()
    events = [e.details for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action == "contacts.name_sounds_changed"]
    assert events == [{"count": 2}, {"count": 1}]


def test_two_sounds_for_the_same_name_are_refused(admin_client, tenant):
    r = admin_client.put(_url(tenant), json=[{"name": "Johann", "say_as": "Yohann"},
                                             {"name": "johann", "say_as": "Yo-hann"}], headers=H)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "items", 1, "name"]


def test_names_are_tidied_before_they_are_compared(admin_client, tenant):
    r = admin_client.put(_url(tenant), json=[{"name": "Johann  X", "say_as": "Yohann"},
                                             {"name": "johann x", "say_as": "Yo"}], headers=H)
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "items", 1, "name"]
    admin_client.put(_url(tenant), json=[{"name": "  Johann   X ", "say_as": "Yohann"}], headers=H)
    assert admin_client.get(_url(tenant)).json() == [{"name": "Johann X", "say_as": "Yohann"}]


def test_the_list_is_capped_at_a_hundred(admin_client, tenant):
    def many(n):
        return [{"name": f"Name{'abcdefghij'[i % 10]}{'klmnopqrst'[i // 10 % 10]}", "say_as": "Nay"} for i in range(n)]

    assert admin_client.put(_url(tenant), json=many(100), headers=H).status_code == 200
    assert admin_client.put(_url(tenant), json=many(101), headers=H).status_code == 422


def test_replacing_one_organisations_list_leaves_another_alone(db, admin_client, tenant):
    from tests.conftest import make_tenant

    other = make_tenant(db, "Other Co", "other")
    db.add(NameSound(tenant_id=other.id, name="Johann", say_as="Yohann"))
    db.commit()
    assert admin_client.put(_url(tenant), json=[{"name": "Johann", "say_as": "Yo-hann"}], headers=H).status_code == 200
    admin_client.put(_url(tenant), json=[], headers=H)
    db.expire_all()
    assert [(s.name, s.say_as) for s in db.query(NameSound).filter_by(tenant_id=other.id)] == [("Johann", "Yohann")]


def test_a_bad_name_or_respelling_is_refused(admin_client, tenant):
    assert admin_client.put(_url(tenant), json=[{"name": "<b>", "say_as": "Bee"}], headers=H).status_code == 422
    assert admin_client.put(_url(tenant), json=[{"name": "Bee", "say_as": "B4"}], headers=H).status_code == 422


def _fake_speech(monkeypatch, captured):
    import telephony.gemini_audio_bridge as bridge

    async def fake(connector, model, text, *, timeout=20, voice=None):
        captured.append((text, voice))
        return b"\0\0" * 10

    monkeypatch.setattr(bridge, "synthesize_announcement", fake)
    monkeypatch.setattr(bridge, "gemini_connector", lambda key: None)
    monkeypatch.setattr(voice_service.gemini_key, "current", lambda: "k")


def test_the_say_preview_returns_keevas_voice_for_the_respelling(admin_client, tenant, monkeypatch):
    captured = []
    _fake_speech(monkeypatch, captured)
    r = admin_client.post(_url(tenant, "/contacts/say"), json={"say_as": "Yohann"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert captured == [("Yohann", tenant.ai_voice)]


def test_the_preview_says_sorry_when_keeva_cannot_speak(admin_client, tenant, monkeypatch):
    import telephony.gemini_audio_bridge as bridge

    async def broken(*a, **k):
        raise RuntimeError("busy")

    _fake_speech(monkeypatch, [])
    monkeypatch.setattr(bridge, "synthesize_announcement", broken)
    r = admin_client.post(_url(tenant, "/contacts/say"), json={"say_as": "Yohann"}, headers=H)
    assert r.status_code == 503 and "can't say it right now" in r.json()["detail"]


def test_the_preview_refuses_digits_and_is_rate_limited(admin_client, tenant, monkeypatch):
    captured = []
    _fake_speech(monkeypatch, captured)
    say = lambda text: admin_client.post(_url(tenant, "/contacts/say"), json={"say_as": text}, headers=H)  # noqa: E731
    assert [say("Yohann").status_code for _ in range(9)] == [200] * 9
    assert say("4").status_code == 422 and captured == [("Yohann", tenant.ai_voice)] * 9  # refused, never spoken
    assert say("Yohann").status_code == 429  # the 11th in a minute


def test_each_person_gets_their_own_ten_previews_a_minute(db, admin_client, tenant, app, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.models import MemberRole
    from tests.conftest import make_member

    _fake_speech(monkeypatch, [])
    other = authenticate(TestClient(app), make_member(db, tenant, "second@test.com", MemberRole.admin))
    say = lambda client: client.post(_url(tenant, "/contacts/say"), json={"say_as": "Yohann"}, headers=H).status_code  # noqa: E731
    assert [say(admin_client) for _ in range(11)] == [200] * 10 + [429]
    assert [say(other) for _ in range(11)] == [200] * 10 + [429]


def _contact(db, tenant, **fields):
    contact = Contact(tenant_id=tenant.id, name="Johann", number="+971501234567", **fields)
    db.add(contact)
    db.commit()
    return contact


def test_accepting_a_sound_suggestion_sets_how_to_say_it(db, admin_client, tenant):
    contact = _contact(db, tenant, suggested_say_as="Yohann")
    url = _url(tenant, f"/contacts/{contact.id}/suggestion")
    r = admin_client.post(url, json={"accept": True, "field": "say_as"}, headers=H)
    assert r.status_code == 200
    assert (r.json()["say_as"], r.json()["suggested_say_as"]) == ("Yohann", None)
    assert admin_client.post(url, json={"accept": True, "field": "say_as"}, headers=H).status_code == 409
    db.expire_all()
    event = [e.details for e in db.query(AuditEvent) if e.action == "contact.updated"]
    assert event[-1]["changed"] == ["say_as"] and event[-1]["suggested"] is True


def test_dismissing_a_sound_suggestion_stops_it_coming_back(db, admin_client, tenant):
    from datetime import datetime

    from backend.models import CallLog, Disposition
    from backend.services import returning_callers

    contact = _contact(db, tenant, suggested_say_as="Yohann")
    r = admin_client.post(_url(tenant, f"/contacts/{contact.id}/suggestion"),
                          json={"accept": False, "field": "say_as"}, headers=H)
    assert r.status_code == 200 and r.json()["suggested_say_as"] is None
    db.refresh(contact)
    assert (contact.dismissed_say_as, contact.say_as) == ("Yohann", None)
    call = CallLog(tenant_id=tenant.id, caller_id="0501234567", caller_name="Johann", caller_say_as="Yohann", disposition=Disposition.completed,
                   started_at=datetime(2026, 11, 12, 10, 0))
    db.add(call)
    db.commit()
    returning_callers.after_call(db, tenant, call)
    assert contact.suggested_say_as is None
    call.caller_say_as = "Yo-hann"
    returning_callers.after_call(db, tenant, call)
    assert contact.suggested_say_as == "Yo-hann"
    contact.say_as = "Yo-hann"
    contact.suggested_say_as = None
    returning_callers.after_call(db, tenant, call)
    assert contact.suggested_say_as is None


def test_dismissing_with_nothing_pending_is_a_conflict(db, admin_client, tenant):
    contact = _contact(db, tenant)
    r = admin_client.post(_url(tenant, f"/contacts/{contact.id}/suggestion"),
                          json={"accept": False, "field": "say_as"}, headers=H)
    assert r.status_code == 409
