"""Per-department transfer options: saved with the organisation, validated, and sent to telephony without addresses."""
from backend.config import settings

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
WARM = {"transfer": "warm", "notes_email": "billing@acme.example.com", "send_notes": "always", "ring": "department"}


def save(client, tenant, options, **more):
    return client.put(f"/api/tenants/{tenant.id}", json={"department_options": options, **more}, headers=H)


def test_options_saved_and_returned(admin_client, tenant):
    resp = save(admin_client, tenant, {"billing": WARM})
    assert resp.status_code == 200, resp.json()
    assert resp.json()["department_options"] == {"billing": WARM}
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["department_options"] == {"billing": WARM}


def test_options_default_to_empty(admin_client, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["department_options"] == {}


def test_notes_need_an_email(admin_client, tenant):
    resp = save(admin_client, tenant, {"billing": {"transfer": "warm", "notes_email": None, "send_notes": "always"}})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Choose a notes email before sending notes."


def test_cold_transfer_cannot_ask_the_colleague(admin_client, tenant):
    resp = save(admin_client, tenant, {"billing": {**WARM, "transfer": "cold", "send_notes": "ask"}})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "A cold transfer can't ask the colleague."


def test_unknown_department_is_refused(admin_client, tenant):
    resp = save(admin_client, tenant, {"sales": WARM})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "There's no department called sales."


def test_options_can_arrive_with_the_departments_they_name(admin_client, tenant):
    resp = save(admin_client, tenant, {"sales": WARM}, department_extensions={"sales": "1003"})
    assert resp.status_code == 200, resp.json()
    assert resp.json()["department_options"] == {"sales": WARM}


def test_options_for_missing_department_ignored(admin_client, db, tenant):
    save(admin_client, tenant, {"billing": WARM, "support": {**WARM, "notes_email": "s@acme.example.com"}})
    # billing is renamed to accounts: its options go, support's stay
    resp = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                            json={"department_extensions": {"accounts": "1001", "support": "1002"}})
    assert resp.status_code == 200
    assert set(resp.json()["department_options"]) == {"support"}
    # a department of the old name coming back doesn't resurrect them
    resp = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                            json={"department_extensions": {"billing": "1001", "support": "1002"}})
    assert set(resp.json()["department_options"]) == {"support"}


def test_options_for_a_deleted_department_never_reach_telephony(client, db, tenant):
    tenant.department_options = {"ghost": WARM, "support": WARM}
    db.commit()
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert set(body["department_options"]) == {"support"}


def test_viewer_cannot_change_options(viewer_client, tenant):
    resp = save(viewer_client, tenant, {"billing": WARM})
    assert resp.status_code == 403


def test_changes_are_audited(admin_client, db, tenant):
    from sqlalchemy import select

    from backend.models import AuditEvent

    save(admin_client, tenant, {"billing": WARM})
    db.expire_all()
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated")).all()
    assert event.details["changes"]["department_options"] == [{}, {"billing": WARM}]


def test_telephony_config_has_no_email_addresses(client, db, tenant):
    tenant.department_options = {"billing": WARM, "support": {"transfer": "cold", "notes_email": None,
                                                              "send_notes": "never"}}
    db.commit()
    resp = client.get(f"/internal/config/{tenant.id}", headers=SECRET)
    assert resp.json()["department_options"] == {
        "billing": {"transfer": "warm", "send_notes": "always", "ring": "department"},
        "support": {"transfer": "cold", "send_notes": "never", "ring": "department"},
    }
    assert "acme.example.com" not in resp.text and "notes_email" not in resp.text


def test_a_department_can_ring_the_fallback_extension(admin_client, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={
        "ai_fallback_extension": "100", "department_options": {"billing": {**WARM, "ring": "fallback"}}})
    assert resp.status_code == 200, resp.json()
    assert resp.json()["department_options"]["billing"]["ring"] == "fallback"


def test_ringing_the_fallback_needs_a_fallback_extension(admin_client, db, tenant):
    tenant.ai_fallback_extension = ""
    db.commit()
    resp = save(admin_client, tenant, {"billing": {**WARM, "ring": "fallback"}})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Set a fallback extension before sending a department's calls there."


def test_telephony_is_told_which_phone_a_department_rings(client, db, tenant):
    tenant.department_options = {"billing": {**WARM, "ring": "fallback"}, "support": {**WARM, "notes_email": None,
                                                                                    "send_notes": "never"}}
    tenant.department_extensions = {"billing": "1001", "support": "1002"}
    db.commit()
    options = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["department_options"]
    assert options["billing"]["ring"] == "fallback"
    assert options["support"]["ring"] == "department"  # saved before the choice existed: its own phone
