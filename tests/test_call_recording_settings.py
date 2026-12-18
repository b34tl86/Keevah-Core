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
    assert call_recording.problem(tenant, True) == call_recording.NEEDS_NOTICE
    assert call_recording.problem(tenant, False) == call_recording.NEEDS_NOTICE  # the notice is checked first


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


# ---- the notice must be on; excluded departments can't be renamed away; no duplicates
def test_recording_is_refused_while_the_notice_is_off(admin_client, tenant, with_ffmpeg):
    assert put(admin_client, tenant, {"ai_notice_template": RECORDED}).status_code == 200
    assert put(admin_client, tenant, {"ai_notice_enabled": False}).status_code == 200
    resp = put(admin_client, tenant, {"call_recording_enabled": True})
    assert resp.status_code == 422 and "notice" in resp.json()["detail"]


def test_one_request_may_turn_the_notice_on_and_recording_on(admin_client, tenant, with_ffmpeg):
    assert put(admin_client, tenant, {"ai_notice_template": RECORDED, "ai_notice_enabled": False}).status_code == 200
    resp = put(admin_client, tenant, {"ai_notice_enabled": True, "call_recording_enabled": True})
    assert resp.status_code == 200 and resp.json()["call_recording_enabled"] is True


@pytest.fixture
def billing_excluded(admin_client, tenant):
    assert put(admin_client, tenant, {"call_recording_excluded_departments": ["billing"]}).status_code == 200


def test_an_excluded_department_cannot_be_removed_or_renamed(admin_client, tenant, billing_excluded):
    for departments in ({"support": "1002"}, {"accounts": "1001", "support": "1002"}):
        resp = put(admin_client, tenant, {"department_extensions": departments})
        assert resp.status_code == 422 and "billing" in resp.json()["detail"] and "recording" in resp.json()["detail"]


def test_an_excluded_department_may_go_with_its_exclusion(admin_client, tenant, billing_excluded):
    resp = put(admin_client, tenant, {"department_extensions": {"accounts": "1001", "support": "1002"},
                                      "call_recording_excluded_departments": ["accounts"]})
    assert resp.status_code == 200 and resp.json()["call_recording_excluded_departments"] == ["accounts"]


def test_removing_a_department_that_is_not_excluded_is_unaffected(admin_client, tenant, billing_excluded):
    assert put(admin_client, tenant, {"department_extensions": {"billing": "1001"}}).status_code == 200


def test_excluded_departments_are_saved_without_duplicates_in_order(admin_client, tenant):
    resp = put(admin_client, tenant, {"call_recording_excluded_departments": ["support", "billing", "support"]})
    assert resp.status_code == 200 and resp.json()["call_recording_excluded_departments"] == ["support", "billing"]
    assert put(admin_client, tenant, {"call_recording_excluded_departments": ["support", "billing", "billing"]}
               ).status_code == 200


# ---- the notice is judged on its own words, as callers hear it, on every save while recording is on
NAMED_RECORDED = "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call is recorded."


def test_says_recorded_does_not_take_a_negation_as_recorded():
    assert not ai_notice.says_recorded("This call is not recorded.")
    assert not ai_notice.says_recorded("This call isn't being recorded.")
    assert not ai_notice.says_recorded("We are never recording.")
    assert ai_notice.says_recorded("This call is recorded, not shared.")


NEGATED = ["This call will not be recorded.", "This call won't be recorded.", "This call will never be recorded.",
           "This call isn\u2019t recorded.", "This call is not  recorded.", "This call is NOT\trecorded.",
           "No recording is made.", "This call is unrecorded.", "This call won\u2019t be RECORDED."]
SAYS_IT = ["This call is recorded.", "This call may be recorded and transcribed.", "We record this call.",
           "Calls are recorded so we can help you better.", "This call is recorded, not shared."]


@pytest.mark.parametrize("text", NEGATED)
def test_a_negated_recorded_never_counts(text):
    assert not ai_notice.says_recorded(text)


@pytest.mark.parametrize("text", SAYS_IT)
def test_a_plain_recorded_counts(text):
    assert ai_notice.says_recorded(text)


@pytest.mark.parametrize("text", NEGATED[:4])
def test_with_recording_on_a_negated_wording_is_refused(admin_client, tenant, recording_on, text):
    template = f"Hello, you're through to the AI assistant at {{organisation}}. {text} It is transcribed."
    assert _refused(put(admin_client, tenant, {"ai_notice_template": template}))


def test_an_organisation_name_does_not_say_recorded_for_the_notice(admin_client, db, tenant, with_ffmpeg):
    tenant.name = "Northside Recording Studio"
    db.commit()
    assert call_recording.problem(tenant, True) == call_recording.NEEDS_NOTICE
    resp = put(admin_client, tenant, {"call_recording_enabled": True})
    assert resp.status_code == 422 and resp.json()["detail"] == call_recording.NEEDS_NOTICE


def test_a_receptionist_name_does_not_say_recorded_for_the_notice(db, tenant):
    tenant.receptionist_name = "Recording Rita"
    db.commit()
    assert call_recording.problem(tenant, True) == call_recording.NEEDS_NOTICE


def test_with_recording_on_clearing_the_receptionist_name_a_wording_needs_is_refused(admin_client, db, tenant,
                                                                                     with_ffmpeg):
    assert put(admin_client, tenant, {"receptionist_name": "Sarah", "ai_notice_template": NAMED_RECORDED,
                                      "call_recording_enabled": True}).status_code == 200
    resp = put(admin_client, tenant, {"receptionist_name": None})
    assert resp.status_code == 422 and resp.json()["detail"] == call_recording.KEEP_NOTICE_DEFAULT
    db.expire_all()
    assert db.get(Tenant, tenant.id).receptionist_name == "Sarah"


def test_with_recording_on_a_rename_that_pushes_the_notice_past_its_length_is_refused(super_admin_client, tenant,
                                                                                      with_ffmpeg):
    long_recorded = "Hello from the AI assistant at {organisation}. This call is recorded." + " Thanks." * 18
    assert put(super_admin_client, tenant, {"ai_notice_template": long_recorded,
                                      "call_recording_enabled": True}).status_code == 200
    resp = put(super_admin_client, tenant, {"name": "A much longer organisation name than before, Limited"})
    assert resp.status_code == 422 and resp.json()["detail"] == call_recording.KEEP_NOTICE_DEFAULT


def test_with_recording_on_an_unrelated_save_is_accepted(admin_client, tenant, recording_on):
    assert put(admin_client, tenant, {"call_recording_keep_days": 30}).status_code == 200


def _config(client, tenant, caller=None):
    params = {"caller": caller} if caller else None
    return client.get(f"/internal/config/{tenant.id}", headers=SECRET, params=params).json()["recording"]


def test_the_telephony_config_says_off_when_callers_would_not_hear_recorded(client, db, tenant):
    # However the organisation got here (an older save, a restore), the telephony service never records under a
    # notice that doesn't say so.
    tenant.call_recording_enabled = True
    tenant.ai_notice_template = NAMED_RECORDED
    tenant.receptionist_name = None  # callers hear the default without a name: "transcribed"
    db.commit()
    assert _config(client, tenant)["enabled"] is False
    tenant.receptionist_name = "Sarah"
    db.commit()
    assert _config(client, tenant)["enabled"] is True
    tenant.ai_notice_enabled = False
    db.commit()
    assert _config(client, tenant)["enabled"] is False


def test_the_telephony_config_says_off_for_a_caller_on_the_do_not_record_list(client, db, tenant):
    from backend.models import CallerOptOut
    from backend.services import caller_data
    from backend.services.phone_numbers import e164

    tenant.call_recording_enabled = True
    tenant.ai_notice_template = RECORDED
    db.add(CallerOptOut(tenant_id=tenant.id,
                        number_hash=caller_data.opt_out_hash(tenant.id, e164("+15550001234", tenant.country_code))))
    db.commit()
    assert _config(client, tenant, "+15550001234")["enabled"] is False
    assert _config(client, tenant, "+15550009999")["enabled"] is True
    assert _config(client, tenant)["enabled"] is True  # a withheld number: nobody to look up
