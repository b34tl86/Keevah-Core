"""API tokens and the public API under /api/v1 (#40)."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from limits import parse
from sqlalchemy import select

from backend.database import utcnow
from backend.models import ApiToken, AuditEvent, CallLog, Disposition, Role
from backend.services import api_tokens
from tests.conftest import authenticate, make_call_log, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
ALL_SCOPES = ["calls:read", "messages:read", "messages:write"]


def _make_token(admin_client, tenant, scopes=ALL_SCOPES, **body) -> dict:
    resp = admin_client.post(f"/api/tenants/{tenant.id}/api-tokens",
                             json={"name": "CRM", "scopes": scopes, **body}, headers=H)
    assert resp.status_code == 201, resp.json()
    return resp.json()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def api(app):
    """A client with no cookies at all: what another system is."""
    return TestClient(app)


@pytest.fixture
def calls(db, tenant, bluebay):
    ours = make_call_log(db, tenant, call_uuid="00000000-0000-0000-0000-0000000000a1", action_items=["Send invoice"])
    message = make_call_log(db, tenant, call_uuid="00000000-0000-0000-0000-0000000000a2",
                            disposition=Disposition.voicemail, voicemail_message="Ring me back",
                            callback_number="+15550002222", started_at=datetime(2026, 10, 21, 9, 0))
    test = make_call_log(db, tenant, call_uuid="00000000-0000-0000-0000-0000000000a3", is_test=True)
    theirs = make_call_log(db, bluebay, call_uuid="00000000-0000-0000-0000-0000000000b1",
                           disposition=Disposition.voicemail, voicemail_message="Bluebay's message")
    return {"ours": ours, "message": message, "test": test, "theirs": theirs}


# ------------------------------------------------------------------ Settings → API tokens


def test_a_token_is_shown_once_and_stored_hashed(admin_client, db, tenant):
    made = _make_token(admin_client, tenant, expires_in_days=30)
    token = made["token"]
    assert token.startswith(made["prefix"] + "_") and made["prefix"].startswith("kv_")
    row = db.get(ApiToken, made["id"])
    assert row.token_hash == api_tokens.hash_token(token) and token not in (row.token_hash, row.lookup)
    assert timedelta(days=29) < row.expires_at - utcnow() <= timedelta(days=30)
    listed = admin_client.get(f"/api/tenants/{tenant.id}/api-tokens").json()
    assert "token" not in listed[0] and listed[0]["prefix"] == made["prefix"]
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "api_token.created"))
    assert line.details == {"name": "CRM", "prefix": made["prefix"], "scopes": ALL_SCOPES,
                            "expires": row.expires_at.date().isoformat()}


def test_a_token_that_never_expires(admin_client, db, tenant):
    made = _make_token(admin_client, tenant, expires_in_days=None)
    assert made["expires_at"] is None


def test_only_the_offered_expiries_and_scopes(admin_client, tenant):
    base = f"/api/tenants/{tenant.id}/api-tokens"
    assert admin_client.post(base, json={"name": "x", "scopes": ["calls:read"], "expires_in_days": 7},
                             headers=H).status_code == 422
    assert admin_client.post(base, json={"name": "x", "scopes": ["calls:delete"]}, headers=H).status_code == 422
    assert admin_client.post(base, json={"name": "x", "scopes": []}, headers=H).status_code == 422


def test_nobody_gives_a_token_more_than_they_can_do(app, db, tenant):
    role = Role(tenant_id=tenant.id, name="Integrator", description="", caps=["integrations.manage", "calls.view"],
                is_builtin=False)
    db.add(role)
    db.commit()
    client = authenticate(TestClient(app), make_member(db, tenant, "integrator@test.com", role))
    base = f"/api/tenants/{tenant.id}/api-tokens"
    assert client.post(base, json={"name": "x", "scopes": ["messages:write"]}, headers=H).status_code == 403
    assert client.post(base, json={"name": "x", "scopes": ["calls:read"]}, headers=H).status_code == 201


def test_revoking_is_audited_and_the_token_stops_working(admin_client, api, db, tenant, calls):
    made = _make_token(admin_client, tenant)
    assert api.get("/api/v1/calls", headers=_bearer(made["token"])).status_code == 200
    assert admin_client.delete(f"/api/tenants/{tenant.id}/api-tokens/{made['id']}", headers=H).status_code == 204
    assert api.get("/api/v1/calls", headers=_bearer(made["token"])).status_code == 401
    assert admin_client.delete(f"/api/tenants/{tenant.id}/api-tokens/{made['id']}", headers=H).status_code == 204
    revoked = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "api_token.revoked")))
    assert len(revoked) == 1 and revoked[0].details["prefix"] == made["prefix"]


def test_another_organisations_token_cant_be_revoked(admin_client, db, tenant, bluebay):
    row, _token = api_tokens.create(db, bluebay.id, "Theirs", ["calls:read"], None, None)
    db.commit()
    assert admin_client.delete(f"/api/tenants/{tenant.id}/api-tokens/{row.id}", headers=H).status_code == 404
    db.expire_all()
    assert db.get(ApiToken, row.id).revoked_at is None


# ------------------------------------------------------------------ the public API


def test_calls_are_listed_newest_first_for_the_tokens_organisation_only(admin_client, api, tenant, calls):
    token = _make_token(admin_client, tenant)["token"]
    body = api.get("/api/v1/calls", headers=_bearer(token)).json()
    assert [c["id"] for c in body["items"]] == [calls["message"].id, calls["ours"].id]  # no test call, not Bluebay's
    assert body["total"] == 2 and body["page"] == 1 and body["page_size"] == 25
    first = body["items"][1]
    assert first["caller_number"] == "+15550001111" and first["outcome"] == "completed"
    assert first["started_at"] == "2026-10-20T09:30:00Z"
    with_tests = api.get("/api/v1/calls", params={"include_tests": "true"}, headers=_bearer(token)).json()
    assert with_tests["total"] == 3


def test_calls_filter_and_page(admin_client, api, tenant, calls):
    token = _make_token(admin_client, tenant)["token"]
    only = api.get("/api/v1/calls", params={"outcome": "voicemail"}, headers=_bearer(token)).json()
    assert [c["id"] for c in only["items"]] == [calls["message"].id]
    day = api.get("/api/v1/calls", params={"date_from": "2026-10-20", "date_to": "2026-10-20"},
                  headers=_bearer(token)).json()
    assert [c["id"] for c in day["items"]] == [calls["ours"].id]
    second = api.get("/api/v1/calls", params={"page": 2, "page_size": 1}, headers=_bearer(token)).json()
    assert [c["id"] for c in second["items"]] == [calls["ours"].id] and second["total"] == 2
    assert api.get("/api/v1/calls", params={"page_size": 101}, headers=_bearer(token)).status_code == 422


def test_one_call_with_its_summary(admin_client, api, tenant, calls):
    token = _make_token(admin_client, tenant)["token"]
    body = api.get(f"/api/v1/calls/{calls['ours'].id}", headers=_bearer(token)).json()
    assert body["summary"] == "Asked about an invoice." and body["action_items"] == ["Send invoice"]
    assert "transcript" not in body and "transcripts" not in body


def test_no_cross_organisation_access(admin_client, api, db, tenant, bluebay, calls):
    token = _make_token(admin_client, tenant)["token"]
    theirs = calls["theirs"].id
    assert api.get(f"/api/v1/calls/{theirs}", headers=_bearer(token)).status_code == 404
    assert api.post(f"/api/v1/messages/{theirs}/returned", headers=_bearer(token)).status_code == 404
    messages = api.get("/api/v1/messages", params={"state": "all"}, headers=_bearer(token)).json()
    assert theirs not in [m["id"] for m in messages["items"]]
    db.expire_all()
    assert db.get(CallLog, theirs).returned_at is None
    # ?tenant_id= names nothing here: the token decides the organisation
    named = api.get("/api/v1/calls", params={"tenant_id": bluebay.id}, headers=_bearer(token)).json()
    assert theirs not in [c["id"] for c in named["items"]]


def test_messages_and_marking_one_returned(admin_client, api, db, tenant, calls):
    token = _make_token(admin_client, tenant)["token"]
    waiting = api.get("/api/v1/messages", headers=_bearer(token)).json()
    assert [m["id"] for m in waiting["items"]] == [calls["message"].id]
    assert waiting["items"][0]["message"] == "Ring me back"
    # No CSRF header and no cookies: the token is all it takes.
    assert api.post(f"/api/v1/messages/{calls['message'].id}/returned", headers=_bearer(token)).status_code == 204
    assert api.post(f"/api/v1/messages/{calls['message'].id}/returned", headers=_bearer(token)).status_code == 204
    assert api.get("/api/v1/messages", headers=_bearer(token)).json()["total"] == 0
    returned = api.get("/api/v1/messages", params={"state": "returned"}, headers=_bearer(token)).json()
    assert returned["items"][0]["returned_at"].endswith("Z")
    lines = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.message_returned")))
    assert len(lines) == 1 and lines[0].actor_role == "api_token" and lines[0].details["via"] == "API"
    assert token not in str(lines[0].details)
    # A call that isn't a message is no message.
    assert api.post(f"/api/v1/messages/{calls['ours'].id}/returned", headers=_bearer(token)).status_code == 404


def test_each_route_needs_its_scope(admin_client, api, tenant, calls):
    reader = _make_token(admin_client, tenant, scopes=["calls:read"])["token"]
    assert api.get("/api/v1/calls", headers=_bearer(reader)).status_code == 200
    assert api.get("/api/v1/messages", headers=_bearer(reader)).status_code == 403
    assert api.post(f"/api/v1/messages/{calls['message'].id}/returned", headers=_bearer(reader)).status_code == 403
    messages = _make_token(admin_client, tenant, scopes=["messages:read"])["token"]
    assert api.get("/api/v1/calls", headers=_bearer(messages)).status_code == 403
    assert api.get(f"/api/v1/calls/{calls['ours'].id}", headers=_bearer(messages)).status_code == 403


@pytest.mark.parametrize("header", [
    None, "", "Bearer", "Basic dXNlcjpwYXNz", "Bearer kv_nothex", "Bearer kv_0123456789ab_" + "x" * 43,
])
def test_anything_but_a_valid_token_is_refused(api, calls, header):
    headers = {} if header is None else {"Authorization": header}
    resp = api.get("/api/v1/calls", headers=headers)
    assert resp.status_code == 401 and resp.headers["WWW-Authenticate"] == "Bearer"


def test_a_right_prefix_with_a_wrong_secret_is_refused(admin_client, api, tenant, calls):
    made = _make_token(admin_client, tenant)
    forged = made["prefix"] + "_" + "A" * 43
    assert api.get("/api/v1/calls", headers=_bearer(forged)).status_code == 401


def test_an_expired_token_is_refused(admin_client, api, db, tenant, calls):
    made = _make_token(admin_client, tenant)
    db.get(ApiToken, made["id"]).expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert api.get("/api/v1/calls", headers=_bearer(made["token"])).status_code == 401


def test_a_switched_off_organisation_answers_nothing(admin_client, api, db, tenant, calls):
    token = _make_token(admin_client, tenant)["token"]
    tenant.is_active = False
    db.commit()
    assert api.get("/api/v1/calls", headers=_bearer(token)).status_code == 401


def test_a_session_cookie_is_no_way_in(admin_client, admin, tenant, calls):
    """Signed in to the dashboard, with the CSRF header too: still 401, the API reads no cookies."""
    for method, path in (("GET", "/api/v1/calls"), ("POST", f"/api/v1/messages/{calls['message'].id}/returned")):
        assert admin_client.request(method, path, headers=H).status_code == 401


def test_last_used_is_recorded(admin_client, api, db, tenant, calls):
    made = _make_token(admin_client, tenant)
    assert made["last_used_at"] is None
    api.get("/api/v1/calls", headers=_bearer(made["token"]))
    db.expire_all()
    assert db.get(ApiToken, made["id"]).last_used_at is not None


def test_each_token_has_its_own_rate_limit(admin_client, api, tenant, calls, monkeypatch):
    monkeypatch.setattr(api_tokens, "RATE", parse("2/minute"))
    one = _make_token(admin_client, tenant)["token"]
    two = _make_token(admin_client, tenant)["token"]
    assert [api.get("/api/v1/calls", headers=_bearer(one)).status_code for _ in range(3)] == [200, 200, 429]
    assert api.get("/api/v1/calls", headers=_bearer(two)).status_code == 200
    limited = api.get("/api/v1/calls", headers=_bearer(one))
    assert int(limited.headers["Retry-After"]) >= 1
