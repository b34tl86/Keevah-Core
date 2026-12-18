"""Super-admin System page: real health checks (never assumed) and the sign-in security policy."""
import asyncio
import tomllib
from pathlib import Path

import pytest

from backend.models import AuditEvent
from backend.services import system_status
from tests.conftest import login

H = {"X-CSRF-Token": "test-csrf-token"}
VERSION = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]


def _check(body, name):
    return next(c for c in body["checks"] if c["name"] == name)


def test_the_suite_never_reaches_a_live_telephony_service():
    """A phone service may be running on this computer (FastAGI on 4573, AudioSocket on 9092). tests/conftest.py
    points every test at port 1, where nothing listens, whatever the shell has set."""
    from backend.config import Settings, settings

    for loaded in (settings, Settings(_env_file=None)):
        assert (loaded.fastagi_host, loaded.fastagi_port) == ("127.0.0.1", 1)
        assert (loaded.audiosocket_host, loaded.audiosocket_port) == ("127.0.0.1", 1)


def test_system_pages_are_super_admin_only(admin_client, viewer_client, client):
    for path in ("/api/system/status", "/api/system/security-policy"):
        assert admin_client.get(path).status_code == 403
        assert viewer_client.get(path).status_code == 403
        assert client.get(path).status_code == 401
    assert admin_client.post("/api/system/checks/gemini", headers=H).status_code == 403


def test_status_reports_version_environment_and_local_checks(super_admin_client):
    body = super_admin_client.get("/api/system/status").json()
    assert body["version"] == VERSION and body["environment"] == "development"
    names = {c["name"] for c in body["checks"]}
    assert names == {"database", "disk", "telephony", "failed_ingest", "live_calls", "ai_problems", "email",
                     "alerts", "ai_notice", "waiting_audio", "asterisk_config"}
    assert _check(body, "database")["status"] == "ok"
    for check in body["checks"]:
        assert check["status"] in {"ok", "warning", "error", "not_configured"}
        assert check["label"] and check["detail"]


def test_telephony_is_ok_only_when_the_service_answers_its_health_check(super_admin_client, monkeypatch):
    from backend.config import settings
    from telephony.fastagi import serve_fastagi

    async def never_called(env):
        raise AssertionError("a health check must not register a call")

    loop = asyncio.new_event_loop()
    server = loop.run_until_complete(serve_fastagi("127.0.0.1", 0, never_called))
    monkeypatch.setattr(settings, "fastagi_host", "127.0.0.1")
    monkeypatch.setattr(settings, "fastagi_port", server.sockets[0].getsockname()[1])

    import threading
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        assert _check(super_admin_client.get("/api/system/status").json(), "telephony")["status"] == "ok"
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(2)
        server.close()

    # Nothing listening any more: reported as down, not assumed fine.
    assert _check(super_admin_client.get("/api/system/status").json(), "telephony")["status"] == "error"


def test_call_records_waiting_for_replay_are_a_warning(super_admin_client, monkeypatch, tmp_path):
    monkeypatch.setattr(system_status, "FAILED_INGEST_DIR", tmp_path)
    assert _check(super_admin_client.get("/api/system/status").json(), "failed_ingest")["status"] == "ok"
    (tmp_path / "abc.json.enc").write_bytes(b"x")
    check = _check(super_admin_client.get("/api/system/status").json(), "failed_ingest")
    assert check["status"] == "warning" and "1 call record" in check["detail"]


def test_status_never_contains_secrets(super_admin_client):
    from backend.config import settings

    text = super_admin_client.get("/api/system/status").text
    for secret in (settings.gemini_api_key, settings.jwt_secret_key, settings.internal_api_secret,
                   settings.db_encrypt_key):
        assert secret not in text


def test_external_checks_run_on_demand(super_admin_client, monkeypatch):
    async def fake_gemini(models, api_key=None):
        return [system_status.Check("gemini_live_model", "Live voice model", "ok", "gemini-3.8-live is available")]

    monkeypatch.setattr(system_status, "check_gemini", fake_gemini)
    body = super_admin_client.post("/api/system/checks/gemini", headers=H).json()
    assert body["checks"][0]["status"] == "ok"


def test_gemini_check_reports_not_configured_without_a_key(super_admin_client, monkeypatch):
    """The packaged app may be set up without a key: the dashboard works, calls don't, and nothing calls Gemini."""
    from google import genai

    from backend.config import settings

    def no_client(*_args, **_kwargs):
        raise AssertionError("Gemini was called without a key")

    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(genai, "Client", no_client)
    checks = super_admin_client.post("/api/system/checks/gemini", headers=H).json()["checks"]
    assert [c["status"] for c in checks] == ["not_configured"]
    assert "No Gemini API key" in checks[0]["detail"]


def test_asterisk_check_reports_not_configured_without_credentials(super_admin_client, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "asterisk_ami_username", "")
    check = super_admin_client.post("/api/system/checks/asterisk", headers=H).json()["checks"][0]
    assert check["status"] == "not_configured"


POLICY = {"lockout_threshold": 10, "lockout_minutes": 15, "password_min_length": 12, "password_require_mix": True,
          "access_minutes": 15, "session_days": 7, "require_two_step_for_admins": False}


def test_security_policy_defaults_update_and_audit(super_admin_client, db):
    assert super_admin_client.get("/api/system/security-policy").json() == POLICY
    resp = super_admin_client.put("/api/system/security-policy",
                                  json={**POLICY, "lockout_threshold": 5, "lockout_minutes": 30}, headers=H)
    assert resp.status_code == 200
    assert super_admin_client.get("/api/system/security-policy").json() == {
        **POLICY, "lockout_threshold": 5, "lockout_minutes": 30}
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="settings.security_policy_updated").all()
    assert event.details == {"before": POLICY, "after": {**POLICY, "lockout_threshold": 5, "lockout_minutes": 30}}


@pytest.mark.parametrize("body", [{**POLICY, "lockout_threshold": 1},
                                  {**POLICY, "lockout_minutes": 0},
                                  {**POLICY, "lockout_threshold": "10"},
                                  {"lockout_threshold": 10}, {**POLICY, "x": 1}])
def test_invalid_security_policies_are_rejected(super_admin_client, body):
    assert super_admin_client.put("/api/system/security-policy", json=body, headers=H).status_code == 422


def test_a_new_policy_applies_to_the_next_sign_in(super_admin_client, client, admin, monkeypatch):
    from backend.middleware.rate_limit import limiter

    super_admin_client.put("/api/system/security-policy", json={**POLICY, "lockout_threshold": 3}, headers=H)
    monkeypatch.setattr(limiter, "enabled", False)
    for _ in range(3):
        login(client, admin.email, "Wrong!Password1")
    assert login(client, admin.email).status_code == 429



# ------------------------------------------------------------------ the meeting dialplan check


class _FakeAmi:
    """Stands in for the manager connection: answers ShowDialPlan with `events`, or raises `error`."""
    events: list[dict] = []
    error: Exception | None = None
    asked: list[dict] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def action_list(self, name, **fields):
        type(self).asked.append({"action": name, **fields})
        if type(self).error is not None:
            raise type(self).error
        return type(self).events


@pytest.fixture
def meeting_ami(monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "asterisk_ami_username", "keevah")
    monkeypatch.setattr(system_status, "AmiClient", _FakeAmi)
    monkeypatch.setattr(system_status, "_meeting_checked", (0.0, None))
    monkeypatch.setattr(system_status, "_consult_checked", (0.0, None))
    _FakeAmi.events, _FakeAmi.error, _FakeAmi.asked = [], None, []
    return _FakeAmi


def test_the_meeting_dialplan_check_warns_when_the_context_is_missing(meeting_ami):
    from backend.services.ami_service import AmiError

    meeting_ami.error = AmiError("Did not find context keevah-meeting")
    check = asyncio.run(system_status.check_meeting_dialplan())
    assert (check.name, check.label, check.status) == ("meeting_dialplan", "Meeting dialplan", "warning")
    assert "[keevah-meeting]" in check.detail and "rings nobody" in check.detail
    assert "scripts/fix-asterisk.sh" in check.detail
    assert meeting_ami.asked == [{"action": "ShowDialPlan", "Context": "keevah-meeting"}]


def test_the_meeting_dialplan_check_warns_when_asterisk_lists_nothing(meeting_ami):
    assert asyncio.run(system_status.check_meeting_dialplan()).status == "warning"


def test_the_meeting_dialplan_check_notices_an_older_copy_without_keevas_line(meeting_ami):
    meeting_ami.events = [{"Extension": "_X."}, {"Extension": "_X."}]
    check = asyncio.run(system_status.check_meeting_dialplan())
    assert check.status == "warning" and "older copy" in check.detail


def test_the_meeting_dialplan_check_is_ok_with_the_current_context(meeting_ami):
    meeting_ami.events = [{"Extension": "_X."}, {"Extension": "keeva"}]
    check = asyncio.run(system_status.check_meeting_dialplan())
    assert check.status == "ok" and "[keevah-meeting]" in check.detail


def test_the_meeting_dialplan_check_says_nothing_when_it_cannot_ask(meeting_ami, monkeypatch):
    from backend.config import settings
    from backend.services.ami_service import AmiAuthError, AmiError

    for error in (AmiError("Permission denied"), AmiAuthError("Authentication failed"), ConnectionRefusedError(),
                  TimeoutError()):
        monkeypatch.setattr(system_status, "_meeting_checked", (0.0, None))
        meeting_ami.error = error
        assert asyncio.run(system_status.check_meeting_dialplan()) is None, error
    monkeypatch.setattr(settings, "asterisk_ami_username", "")
    meeting_ami.error = None
    assert asyncio.run(system_status.check_meeting_dialplan()) is None


def test_the_meeting_dialplan_check_asks_asterisk_once_a_minute(meeting_ami):
    meeting_ami.events = [{"Extension": "keeva"}]
    asyncio.run(system_status.check_meeting_dialplan())
    asyncio.run(system_status.check_meeting_dialplan())
    assert len(meeting_ami.asked) == 1


def test_the_system_page_lists_the_meeting_dialplan_when_it_is_missing(super_admin_client, meeting_ami):
    body = super_admin_client.get("/api/system/status").json()
    assert _check(body, "meeting_dialplan")["status"] == "warning"


def test_the_warm_transfer_dialplan_check_warns_when_the_context_is_missing(meeting_ami):
    from backend.services.ami_service import AmiError

    meeting_ami.error = AmiError("Did not find context keevah-consult")
    check = asyncio.run(system_status.check_consult_dialplan())
    assert check.status == "warning" and "[keevah-consult]" in check.detail and "fix-asterisk.sh" in check.detail
    assert meeting_ami.asked == [{"action": "ShowDialPlan", "Context": "keevah-consult"}]


def test_the_warm_transfer_dialplan_check_is_ok_with_the_context_and_silent_when_it_cannot_ask(meeting_ami, monkeypatch):
    from backend.config import settings

    meeting_ami.events = [{"Extension": "s"}]
    assert asyncio.run(system_status.check_consult_dialplan()).status == "ok"
    monkeypatch.setattr(system_status, "_consult_checked", (0.0, None))
    monkeypatch.setattr(settings, "asterisk_ami_username", "")
    assert asyncio.run(system_status.check_consult_dialplan()) is None
