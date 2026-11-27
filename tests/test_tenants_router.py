from backend.database import utcnow
from backend.models import MemberRole, Tenant
from backend.services.crypto import decrypt_value
from tests.conftest import make_member, make_tenant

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

    async def fake_synth(voice, model):  # no Gemini in tests; the real path is covered in test_voices.py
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

    # Test with draft credentials without saving
    draft = {
        "pbx_host": "192.168.1.99",
        "pbx_port": 7777,
        "ami_username": "draft_user",
        "ami_password": "draft_secret",
    }
    resp2 = admin_client.post(f"/api/tenants/{tenant.id}/test-pbx", json=draft, headers=H)
    assert resp2.status_code == 200
    assert seen == {"host": "192.168.1.99", "port": 7777, "username": "draft_user", "secret": "draft_secret"}
    # Verify tenant in db is untouched
    db.refresh(tenant)
    assert tenant.pbx_host == "10.0.0.5"


def test_test_pbx_forbidden_for_viewer(viewer_client, tenant):
    assert viewer_client.post(f"/api/tenants/{tenant.id}/test-pbx", headers=H).status_code == 403


def test_deactivating_tenant_locks_out_its_users(super_admin_client, admin_client, tenant):
    assert admin_client.get("/auth/me").status_code == 200
    assert super_admin_client.delete(f"/api/tenants/{tenant.id}", headers=H).status_code == 204
    assert admin_client.get("/auth/me").status_code == 401



def test_organisations_list_flags_needs_owner(super_admin_client, db, tenant):
    assert [t["needs_owner"] for t in super_admin_client.get("/api/tenants").json()] == [True]
    owner = make_member(db, tenant, "owner@test.com", MemberRole.owner, accepted=False)  # invited, not yet in
    assert [t["needs_owner"] for t in super_admin_client.get("/api/tenants").json()] == [True]
    owner.memberships[0].accepted_at = utcnow()
    db.commit()
    assert [t["needs_owner"] for t in super_admin_client.get("/api/tenants").json()] == [False]
    assert super_admin_client.get(f"/api/tenants/{tenant.id}").json()["needs_owner"] is False
    owner.is_active = False  # the account switched off: no active Owner
    db.commit()
    assert super_admin_client.get(f"/api/tenants/{tenant.id}").json()["needs_owner"] is True


def _owner_of(db, tenant_id):
    from sqlalchemy import select

    from backend.models import Membership

    db.expire_all()
    return db.scalars(select(Membership).where(Membership.tenant_id == tenant_id,
                                               Membership.role == MemberRole.owner)).one()


def test_a_new_organisation_invites_its_first_owner(super_admin_client, db, invites_on):
    owner = {"email": "ana@example.com", "full_name": "Ana Kaya"}
    t = super_admin_client.post("/api/tenants", json={**NEW_TENANT, "owner": owner},
                                headers={"X-CSRF-Token": "test-csrf-token"}).json()
    assert (t["needs_owner"], _owner_of(db, t["id"]).invite_status) == (True, "pending")
    assert invites_on[-1]["to"] == "ana@example.com"


def test_a_first_owner_who_cant_be_added_leaves_no_organisation(super_admin_client, db, no_mail_server):
    owner = {"email": "ana@example.com", "full_name": "Ana Kaya"}  # an invite, and no way to send one
    resp = super_admin_client.post("/api/tenants", json={**NEW_TENANT, "owner": owner},
                                   headers={"X-CSRF-Token": "test-csrf-token"})
    assert resp.status_code == 503
    db.expire_all()
    assert db.query(Tenant).filter_by(subdomain=NEW_TENANT["subdomain"]).count() == 0


# ---------------------------------------------------------------- allowed email domains for report attachments

def test_domains_are_tidied(admin_client, tenant):
    r = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                         json={"report_attachment_domains": [" @Example.COM ", "example.com", "harbour.ae"]})
    assert r.status_code == 200 and r.json()["report_attachment_domains"] == ["example.com", "harbour.ae"]


import pytest  # noqa: E402


@pytest.mark.parametrize("bad", ["*.evil", "*", "a@b.com", "two words.com", "example", "evil\x07.com", "a\x00b.com",
                                 "x" * 64 + ".com", ("a" * 60 + ".") * 5 + "com", "", "-a.com", "a..com"])
def test_bad_domains_are_refused(admin_client, tenant, bad):
    r = admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": [bad]})
    assert r.status_code == 422


def test_at_most_twenty_domains(admin_client, tenant):
    many = [f"d{i}.example.com" for i in range(21)]
    assert admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                            json={"report_attachment_domains": many}).status_code == 422
    assert admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                            json={"report_attachment_domains": many[:20]}).status_code == 200


def test_managers_cannot_set_attachment_domains(manager_client, tenant):
    r = manager_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["gmail.com"]})
    assert r.status_code == 403


def test_domain_change_audited_with_both_lists(admin_client, db, tenant):
    from tests.schedule_helpers import last_audit
    admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["harbour.ae"]})
    admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["example.com"]})
    line = last_audit(db, "tenant.report_attachment_domains_changed")
    assert line.details == {"before": ["harbour.ae"], "after": ["example.com"]}


def test_an_unchanged_domain_list_is_not_audited(admin_client, db, tenant):
    from sqlalchemy import select
    from backend.models import AuditEvent
    admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["harbour.ae"]})
    admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["harbour.ae"]})
    n = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.report_attachment_domains_changed")).all()
    assert len(n) == 1
