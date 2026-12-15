"""The Gemini API key, entered in the dashboard: stored encrypted, checked with Google first, sent with each call."""
import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, SystemSetting
from backend.services import gemini_key

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
KEY = "AIzaSyD-new-key_0123456789abcdefWXYZ"


@pytest.fixture
def google(monkeypatch):
    """What Google says about a key; tests never reach it."""
    answer = {"verdict": "ok", "asked": []}

    async def fake_check(key, timeout=10):
        answer["asked"].append(key)
        return answer["verdict"]

    monkeypatch.setattr(gemini_key, "check", fake_check)
    return answer


def test_without_one_in_the_dashboard_the_env_key_applies(db, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "env-key-1234567890abcdef")
    assert gemini_key.current(db) == "env-key-1234567890abcdef"
    assert gemini_key.state(db).model_dump() == {"configured": True, "source": "server", "last4": "cdef"}


def test_the_example_placeholder_is_no_key(db, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "your-gemini-api-key-here")
    assert gemini_key.current(db) == ""
    assert gemini_key.state(db).configured is False


def test_saving_one_stores_it_encrypted_and_it_wins_over_env(super_admin_client, db, google, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "env-key-1234567890abcdef")
    response = super_admin_client.put("/api/system/gemini-key", json={"api_key": f"  {KEY} "}, headers=H)
    assert response.status_code == 200, response.text
    assert response.json() == {"configured": True, "source": "dashboard", "last4": "WXYZ"}
    assert google["asked"] == [KEY]

    row = db.get(SystemSetting, "gemini_api_key")
    assert KEY not in str(row.value)  # encrypted at rest
    assert gemini_key.current(db) == KEY
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "settings.gemini_key_updated"))
    assert event.details == {"last4": "WXYZ", "checked_with_google": True}
    assert KEY not in str(event.details)


def test_a_key_google_refuses_is_not_saved(super_admin_client, db, google):
    google["verdict"] = "refused"
    response = super_admin_client.put("/api/system/gemini-key", json={"api_key": KEY}, headers=H)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "api_key"]
    assert db.get(SystemSetting, "gemini_api_key") is None


def test_when_google_cant_be_reached_it_is_saved_as_entered(super_admin_client, db, google):
    google["verdict"] = "unreachable"
    assert super_admin_client.put("/api/system/gemini-key", json={"api_key": KEY}, headers=H).status_code == 200
    assert gemini_key.current(db) == KEY


def test_what_cant_be_a_key_is_refused_before_asking_google(super_admin_client, google):
    for bad in ("short", "has spaces in the middle of it ok", "x" * 201, "semi;colon-0123456789abcdef"):
        assert super_admin_client.put("/api/system/gemini-key", json={"api_key": bad}, headers=H).status_code == 422
    assert google["asked"] == []


def test_reading_it_never_shows_the_key(super_admin_client, db, google):
    super_admin_client.put("/api/system/gemini-key", json={"api_key": KEY}, headers=H)
    body = super_admin_client.get("/api/system/gemini-key").json()
    assert body == {"configured": True, "source": "dashboard", "last4": "WXYZ"}


def test_only_super_admins(admin_client, viewer_client, client):
    for c, code in ((admin_client, 403), (viewer_client, 403), (client, 401)):
        assert c.get("/api/system/gemini-key").status_code == code
        assert c.put("/api/system/gemini-key", json={"api_key": KEY}, headers=H).status_code in (code, 403)


def test_each_call_gets_the_key_in_use(client, db, tenant, super_admin_client, google, monkeypatch):
    """The telephony service is sent the key with the call's settings, so a new one applies to the next call."""
    monkeypatch.setattr(settings, "gemini_api_key", "env-key-1234567890abcdef")
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["gemini_api_key"] == (
        "env-key-1234567890abcdef")
    super_admin_client.put("/api/system/gemini-key", json={"api_key": KEY}, headers=H)
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["gemini_api_key"] == KEY


def test_the_telephony_service_uses_the_calls_key(monkeypatch):
    """A key in the call's settings is used over the service's own (.env's) one."""
    from telephony import server

    seen = []
    monkeypatch.setattr(server, "gemini_connector", lambda key: seen.append(key) or (lambda *_: None))
    service = server.build_service(settings.model_copy(update={"gemini_api_key": "env-key-1234567890abcdef"}))
    config = {"tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "department_extensions": {},
              "ai_fallback_extension": "100"}
    service.bridge_factory({**config, "gemini_api_key": KEY})
    service.bridge_factory({**config, "gemini_api_key": KEY})  # the same key's connector is reused
    service.bridge_factory(config)
    assert seen == [KEY, "env-key-1234567890abcdef"]


HELP = "AIzaSyD-help-key_0123456789abcdefHELP"


def test_ask_for_help_uses_the_main_key_until_it_has_its_own(super_admin_client, db, google, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "env-key-1234567890abcdef")
    assert gemini_key.for_help(db) == "env-key-1234567890abcdef"
    assert super_admin_client.get("/api/system/help-key").json() == {
        "configured": False, "source": None, "last4": None}

    response = super_admin_client.put("/api/system/help-key", json={"api_key": HELP}, headers=H)
    assert response.status_code == 200, response.text
    assert response.json() == {"configured": True, "source": "dashboard", "last4": "HELP"}
    assert HELP not in str(db.get(SystemSetting, "guide_gemini_api_key").value)
    assert gemini_key.for_help(db) == HELP
    assert gemini_key.current(db) == "env-key-1234567890abcdef"  # calls never get it
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "settings.help_key_updated"))
    assert event.details == {"last4": "HELP", "checked_with_google": True}


def test_removing_the_help_key_goes_back_to_the_main_one(super_admin_client, db, google, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "env-key-1234567890abcdef")
    super_admin_client.put("/api/system/help-key", json={"api_key": HELP}, headers=H)
    response = super_admin_client.delete("/api/system/help-key", headers=H)
    assert response.status_code == 200, response.text
    assert response.json()["configured"] is False
    assert gemini_key.for_help(db) == "env-key-1234567890abcdef"
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "settings.help_key_removed"))
    assert super_admin_client.delete("/api/system/help-key", headers=H).status_code == 200  # nothing to remove


def test_a_help_key_google_refuses_is_not_saved(super_admin_client, db, google):
    google["verdict"] = "refused"
    assert super_admin_client.put("/api/system/help-key", json={"api_key": HELP}, headers=H).status_code == 422
    assert db.get(SystemSetting, "guide_gemini_api_key") is None


def test_ask_for_help_asks_gemini_with_its_own_key(super_admin_client, db, google, monkeypatch):
    from backend.services import guide_ask

    used = []

    def client_for(key):
        used.append(key)
        raise guide_ask.Busy  # stop before any request

    monkeypatch.setattr(guide_ask, "_client", client_for)
    super_admin_client.put("/api/system/help-key", json={"api_key": HELP}, headers=H)
    super_admin_client.post("/api/guide/ask", json={"question": "how do I block a number"}, headers=H)
    assert used == [HELP]
