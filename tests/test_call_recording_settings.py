"""Call recording settings (#32): the four fields on the organisation, the rules for switching recording on, who may
change them, the audit line, and what the telephony service is told."""
import shutil

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, Tenant
from backend.services import ai_notice, call_recording

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
RECORDED = "Hello, you're through to the AI assistant at {organisation}. This call is recorded."


def url(tenant) -> str:
    return f"/api/tenants/{tenant.id}"


def put(client, tenant, body):
    return client.put(url(tenant), json=body, headers=H)


@pytest.fixture
def with_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/ffmpeg")


def test_says_recorded_is_case_insensitive():
    assert ai_notice.says_recorded("This call is Recorded.")
    assert ai_notice.says_recorded("We are RECORDING this call.")
    assert not ai_notice.says_recorded("This call is transcribed.")


def test_the_default_notice_does_not_allow_recording(tenant):
    assert "notice" in call_recording.problem(tenant, True)
    assert "ffmpeg" in call_recording.problem(tenant, False) or "notice" in call_recording.problem(tenant, False)


def test_recording_is_refused_while_the_notice_says_only_transcribed(admin_client, tenant, with_ffmpeg):
    resp = put(admin_client, tenant, {"call_recording_enabled": True})
    assert resp.status_code == 422 and "notice" in resp.json()["detail"]


def test_recording_is_accepted_once_the_notice_says_recorded(admin_client, db, tenant, with_ffmpeg):
    assert put(admin_client, tenant, {"ai_notice_template": RECORDED}).status_code == 200
    resp = put(admin_client, tenant, {"call_recording_enabled": True})
    assert resp.status_code == 200 and resp.json()["call_recording_enabled"] is True


def test_recording_is_refused_without_ffmpeg(admin_client, tenant, monkeypatch):
    assert put(admin_client, tenant, {"ai_notice_template": RECORDED}).status_code == 200
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    resp = put(admin_client, tenant, {"call_recording_enabled": True})
    assert resp.status_code == 422 and "ffmpeg" in resp.json()["detail"]


def test_keep_days_is_one_of_the_choices_or_none(admin_client, tenant):
    assert put(admin_client, tenant, {"call_recording_keep_days": 45}).status_code == 422
    assert put(admin_client, tenant, {"call_recording_keep_days": 90}).json()["call_recording_keep_days"] == 90
    resp = put(admin_client, tenant, {"call_recording_keep_days": None})
    assert resp.status_code == 200 and resp.json()["call_recording_keep_days"] is None


def test_excluded_departments_must_exist(admin_client, tenant):
    assert put(admin_client, tenant, {"call_recording_excluded_departments": ["nope"]}).status_code == 422
    resp = put(admin_client, tenant, {"call_recording_excluded_departments": ["billing"]})
    assert resp.status_code == 200 and resp.json()["call_recording_excluded_departments"] == ["billing"]


def test_without_recordings_manage_every_field_is_refused(manager_client, tenant):
    for body in ({"call_recording_enabled": True}, {"call_recording_keep_days": 30},
                 {"call_recording_excluded_departments": ["billing"]}, {"call_recording_in_backups": False}):
        assert put(manager_client, tenant, body).status_code == 403


def test_changing_recording_settings_is_audited_by_field_name(admin_client, db, tenant):
    body = {"call_recording_keep_days": 30, "call_recording_excluded_departments": ["billing"],
            "call_recording_in_backups": False}
    assert put(admin_client, tenant, body).status_code == 200
    db.expire_all()
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "recording.settings_changed")).all()
    assert event.details == {"fields": ["call_recording_excluded_departments", "call_recording_in_backups",
                                        "call_recording_keep_days"]}
    assert "billing" not in repr(event.details)
    updated = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated")).all()
    assert not any("call_recording" in repr(e.details) for e in updated)


def test_an_unchanged_save_writes_no_recording_audit(admin_client, db, tenant):
    assert put(admin_client, tenant, {"call_recording_enabled": False, "call_recording_in_backups": True}).status_code == 200
    db.expire_all()
    assert not db.scalars(select(AuditEvent).where(AuditEvent.action == "recording.settings_changed")).all()


def test_the_telephony_config_carries_recording(client, admin_client, db, tenant, with_ffmpeg):
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["recording"] == {"enabled": False, "excluded_departments": []}
    put(admin_client, tenant, {"ai_notice_template": RECORDED})
    put(admin_client, tenant, {"call_recording_enabled": True, "call_recording_excluded_departments": ["support"]})
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["recording"] == {"enabled": True, "excluded_departments": ["support"]}
    assert db.get(Tenant, tenant.id).call_recording_in_backups is True


# ---- the notice keeps saying "recorded" while recording is on
TRANSCRIBED = "Hello, you're through to the AI assistant at {organisation}. This call is transcribed."
STILL_RECORDED = "Hello from the AI assistant at {organisation}. Calls are recorded."


@pytest.fixture
def recording_on(admin_client, tenant, with_ffmpeg):
    assert put(admin_client, tenant, {"ai_notice_template": RECORDED}).status_code == 200
    assert put(admin_client, tenant, {"call_recording_enabled": True}).status_code == 200


def _refused(resp):
    detail = resp.json()["detail"]
    return resp.status_code == 422 and "recording" in detail and "notice" in detail


def test_with_recording_on_rewording_the_notice_without_recorded_is_refused(admin_client, tenant, recording_on):
    assert _refused(put(admin_client, tenant, {"ai_notice_template": TRANSCRIBED}))
    assert _refused(put(admin_client, tenant, {"ai_notice_template": ""}))  # the default says only transcribed


def test_with_recording_on_switching_the_notice_off_is_refused(admin_client, tenant, recording_on):
    assert _refused(put(admin_client, tenant, {"ai_notice_enabled": False}))


def test_with_recording_on_a_wording_that_still_says_recorded_is_accepted(admin_client, tenant, recording_on):
    assert put(admin_client, tenant, {"ai_notice_template": STILL_RECORDED}).status_code == 200


def test_one_request_may_turn_recording_off_and_drop_recorded(admin_client, db, tenant, recording_on):
    resp = put(admin_client, tenant, {"call_recording_enabled": False, "ai_notice_template": TRANSCRIBED})
    assert resp.status_code == 200 and resp.json()["call_recording_enabled"] is False


def test_one_request_may_turn_recording_on_with_a_new_wording(admin_client, tenant, with_ffmpeg):
    resp = put(admin_client, tenant, {"call_recording_enabled": True, "ai_notice_template": RECORDED})
    assert resp.status_code == 200 and resp.json()["call_recording_enabled"] is True
