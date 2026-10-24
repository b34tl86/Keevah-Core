from backend.models import Tenant
from backend.services.crypto import decrypt_value
from tests.conftest import make_tenant

NEW_TENANT = {
    "name": "New Corp", "subdomain": "newcorp", "pbx_host": "10.0.0.5", "ami_username": "admin",
    "ami_password": "pbx-pass", "ai_persona_prompt": "You are New Corp's receptionist.",
    "ai_fallback_extension": "0", "department_extensions": {"sales": "2001"},
}
H = {"X-CSRF-Token": "test-csrf-token"}


def test_super_admin_can_create_tenant(super_admin_client, db):
    resp = super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H)
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "New Corp"
    assert "ami_password" not in body and "ami_password_enc" not in body
    stored = db.get(Tenant, body["id"])
    assert stored.ami_password_enc != "pbx-pass"
    assert decrypt_value(stored.ami_password_enc) == "pbx-pass"


def test_duplicate_subdomain_conflicts(super_admin_client):
    super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H)
    assert super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).status_code == 409


def test_admin_cannot_create_tenant(admin_client):
    assert admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).status_code == 403


def test_super_admin_sees_all_tenants(super_admin_client, db, tenant):
    make_tenant(db, "Other", "other")
    resp = super_admin_client.get("/api/tenants")
    assert resp.status_code == 200
    assert {t["subdomain"] for t in resp.json()} == {"test", "other"}


def test_admin_cannot_list_tenants(admin_client):
    assert admin_client.get("/api/tenants").status_code == 403


def test_admin_reads_own_tenant_but_not_others(admin_client, db, tenant):
    other = make_tenant(db, "Other", "other")
    assert admin_client.get(f"/api/tenants/{tenant.id}").status_code == 200
    assert admin_client.get(f"/api/tenants/{other.id}").status_code == 404


def test_viewer_cannot_read_tenant_settings(viewer_client, tenant):
    assert viewer_client.get(f"/api/tenants/{tenant.id}").status_code == 403


def test_tenant_voice_selection_and_preview(admin_client, tenant, tmp_path, monkeypatch):
    from backend.services import voice_service

    async def fake_synth(voice):  # no Gemini in tests; the real path is covered in test_voices.py
        return b"\x10\x00" * 2400

    monkeypatch.setattr(voice_service, "_synthesize", fake_synth)
    monkeypatch.setattr(voice_service, "CACHE_DIR", tmp_path)
    # Admin updates tenant voice to Charon
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_voice": "Charon"}, headers=H)
    assert resp.status_code == 200
    assert resp.json()["ai_voice"] == "Charon"

    # List voices
    voices_resp = admin_client.get("/api/voices")
    assert voices_resp.status_code == 200
    voice_ids = [v["id"] for v in voices_resp.json()]
    assert "Aoede" in voice_ids
    assert "Charon" in voice_ids

    # Voice preview audio
    preview_resp = admin_client.get("/api/voices/Charon/preview")
    assert preview_resp.status_code == 200
    assert preview_resp.headers["content-type"] == "audio/wav"
    assert len(preview_resp.content) > 44  # Valid WAV with header


def test_admin_updates_own_persona_and_pbx(admin_client, db, tenant):
    resp = admin_client.put(
        f"/api/tenants/{tenant.id}",
        json={"ai_persona_prompt": "Updated persona", "ami_password": "rotated", "department_extensions": {"hr": "3001"}},
        headers=H,
    )
    assert resp.status_code == 200
    db.expire_all()
    stored = db.get(Tenant, tenant.id)
    assert stored.ai_persona_prompt == "Updated persona"
    assert decrypt_value(stored.ami_password_enc) == "rotated"
    assert stored.department_extensions == {"hr": "3001"}


def test_admin_cannot_change_super_admin_fields(admin_client, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"is_active": False}, headers=H)
    assert resp.status_code == 403


def test_admin_cannot_update_other_tenant(admin_client, db):
    other = make_tenant(db, "Other", "other")
    resp = admin_client.put(f"/api/tenants/{other.id}", json={"ai_persona_prompt": "x"}, headers=H)
    assert resp.status_code == 404


def test_test_pbx_uses_decrypted_credentials(admin_client, db, tenant, monkeypatch):
    from backend.routers import tenants as tenants_router
    from backend.services.crypto import encrypt_value

    tenant.pbx_host, tenant.ami_password_enc = "10.0.0.5", encrypt_value("real-ami-pass")
    db.commit()
    seen = {}

    async def fake_check(host, port, username, secret, **_):
        seen.update(host=host, port=port, username=username, secret=secret)
        return True, "Connected and authenticated"

    monkeypatch.setattr(tenants_router, "check_ami", fake_check)
    resp = admin_client.post(f"/api/tenants/{tenant.id}/test-pbx", headers=H)
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "detail": "Connected and authenticated"}
    assert seen == {"host": "10.0.0.5", "port": 5038, "username": "ami", "secret": "real-ami-pass"}


def test_test_pbx_forbidden_for_viewer(viewer_client, tenant):
    assert viewer_client.post(f"/api/tenants/{tenant.id}/test-pbx", headers=H).status_code == 403


def test_deactivating_tenant_locks_out_its_users(super_admin_client, admin_client, tenant):
    assert admin_client.get("/auth/me").status_code == 200
    assert super_admin_client.delete(f"/api/tenants/{tenant.id}", headers=H).status_code == 204
    assert admin_client.get("/auth/me").status_code == 401


def test_tenant_email_and_smtp_configuration(admin_client, db, tenant, monkeypatch):
    # Configure notification email and SMTP settings
    payload = {
        "notification_email": "reception-leads@example.com",
        "email_trigger": "action_required",
        "smtp_host": "smtp.mailgun.org",
        "smtp_port": 587,
        "smtp_username": "postmaster@example.com",
        "smtp_password": "super-smtp-password",
        "smtp_from_email": "reception@example.com",
        "smtp_use_tls": True,
    }
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json=payload, headers=H)
    assert resp.status_code == 200
    data = resp.json()
    assert data["notification_email"] == "reception-leads@example.com"
    assert data["email_trigger"] == "action_required"
    assert data["smtp_host"] == "smtp.mailgun.org"
    assert data["has_smtp_password"] is True
    assert "smtp_password" not in data

    # Verify password is encrypted in database
    db.expire_all()
    stored = db.get(Tenant, tenant.id)
    assert stored.smtp_password_enc is not None
    assert decrypt_value(stored.smtp_password_enc) == "super-smtp-password"

    # Test /test-smtp endpoint with mocked connection
    from backend.services import email_service

    async def fake_test_smtp(t, recipient=None):
        return True, "Mock connection succeeded"

    monkeypatch.setattr(email_service, "test_smtp_connection", fake_test_smtp)
    test_resp = admin_client.post(f"/api/tenants/{tenant.id}/test-smtp", headers=H)
    assert test_resp.status_code == 200
    assert test_resp.json() == {"ok": True, "detail": "Mock connection succeeded"}

    # Test clearing notification email
    clear_resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"notification_email": None}, headers=H)
    assert clear_resp.status_code == 200
    assert clear_resp.json()["notification_email"] is None
