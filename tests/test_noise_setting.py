"""Per-organisation switch for background-noise reduction on callers' audio (on by default)."""
from sqlalchemy import text

from backend.database import run_migrations
from backend.models import AuditEvent, Tenant

H = {"X-CSRF-Token": "test-csrf-token"}
INTERNAL = {"X-Internal-Secret": "test-internal-secret-123"}


def test_noise_reduction_is_on_for_organisations_by_default(admin_client, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["noise_reduction"] is True


def test_admins_can_turn_it_off_and_the_change_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"noise_reduction": False}, headers=H)
    assert resp.status_code == 200 and resp.json()["noise_reduction"] is False
    db.expire_all()
    assert db.get(Tenant, tenant.id).noise_reduction is False
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"] == {"noise_reduction": [True, False]}


def test_the_setting_must_be_a_real_boolean(admin_client, tenant):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"noise_reduction": "no"}, headers=H).status_code == 422


def test_the_telephony_service_is_told_the_setting(client, db, tenant):
    assert client.get(f"/internal/config/{tenant.id}", headers=INTERNAL).json()["noise_reduction"] is True
    tenant.noise_reduction = False
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=INTERNAL).json()["noise_reduction"] is False


def test_upgrading_an_existing_database_adds_the_setting_switched_on(engine, tenant):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN noise_reduction"))  # a database from before this change
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT noise_reduction FROM tenants WHERE id = :id"), {"id": tenant.id}).scalar() == 1
