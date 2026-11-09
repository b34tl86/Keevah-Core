from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.models import Disposition, MemberRole, Speaker
from backend.schemas.call_log import CallLogIngest
from backend.schemas.member import MemberInvite
from backend.schemas.tenant import TenantCreate, TenantOut, TenantUpdate
from backend.schemas.user import AccountUpdate, OperatorCreate

TENANT = {
    "name": "Acme Corp", "subdomain": "acme", "pbx_host": "192.168.1.10",
    "ami_username": "admin", "ami_password": "s3cret",
    "ai_persona_prompt": "You are the Acme receptionist.", "ai_fallback_extension": "100",
    "department_extensions": {"billing": "1001", "tech_support": "1002"},
}


def test_tenant_create_valid():
    t = TenantCreate.model_validate(TENANT)
    assert t.pbx_port == 5038
    assert t.department_extensions["billing"] == "1001"


@pytest.mark.parametrize("field,value", [
    ("ai_fallback_extension", "100&PJSIP/evil"),
    ("ai_fallback_extension", "1 00"),
    ("subdomain", "Bad_Sub"),
    ("pbx_host", "host;rm -rf"),
    ("pbx_port", 70000),
    ("pbx_port", "5038"),  # strict: no str→int coercion
])
def test_tenant_create_rejects_invalid(field, value):
    with pytest.raises(ValidationError):
        TenantCreate.model_validate({**TENANT, field: value})


def test_department_extension_values_validated():
    with pytest.raises(ValidationError):
        TenantCreate.model_validate({**TENANT, "department_extensions": {"billing": "1001,PJSIP/x"}})
    with pytest.raises(ValidationError):
        TenantCreate.model_validate({**TENANT, "department_extensions": {"Bad Key": "1001"}})


def test_tenant_out_never_exposes_ami_password():
    assert not {"ami_password", "ami_password_enc"} & set(TenantOut.model_fields)


def test_tenant_update_tracks_only_sent_fields():
    u = TenantUpdate.model_validate({"ai_persona_prompt": "New prompt"})
    assert u.model_fields_set == {"ai_persona_prompt"}


USER = {"email": "New.User@Test.com", "full_name": "New User", "role": "staff"}


def test_member_invite_accepts_role_string_and_lowercases_email():
    u = MemberInvite.model_validate(USER)
    assert u.role == MemberRole.staff
    assert u.email == "new.user@test.com"
    assert u.invite is True and u.password is None


def test_user_passwords_are_capped_here_and_checked_against_the_live_rules_in_the_router():
    # The rules (length, character mix) are a runtime setting; see tests/test_sign_in_rules.py.
    operator = {"email": "op@test.com", "full_name": "Op", "password": "password123"}
    assert OperatorCreate.model_validate(operator).password == "password123"
    assert AccountUpdate.model_validate({"full_name": "X"}).password is None
    with pytest.raises(ValidationError):
        OperatorCreate.model_validate({**operator, "password": "x" * 257})
    with pytest.raises(ValidationError):  # an invite and a password: one or the other
        MemberInvite.model_validate({**USER, "password": "N3w!UserPassw0rd"})


INGEST = {
    "call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "caller_id": "+15550001234",
    "disposition": "transferred", "duration_seconds": 61,
    "started_at": "2026-10-23T10:00:00", "ended_at": "2026-10-23T10:01:01",
    "transferred_to_extension": "1001", "transfer_warm": True,
    "action_items": ["Send invoice copy"],
    "transcripts": [{"speaker": "caller", "text": "Hi", "timestamp_ms": 0}],
}


def test_call_log_ingest_parses_iso_datetimes_and_enums():
    c = CallLogIngest.model_validate(INGEST)
    assert c.started_at == datetime(2026, 10, 23, 10, 0, 0)
    assert c.disposition == Disposition.transferred
    assert c.transcripts[0].speaker == Speaker.caller


@pytest.mark.parametrize("patch", [
    {"tenant_id": 1},
    {"duration_seconds": -1},
    {"call_uuid": "not-a-uuid"},
    {"disposition": "exploded"},
])
def test_call_log_ingest_rejects_invalid(patch):
    with pytest.raises(ValidationError):
        CallLogIngest.model_validate({**INGEST, **patch})
