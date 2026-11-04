import pytest
from sqlalchemy import select

from backend.models import AuditEvent, Tenant
from backend.services.crypto import decrypt_value
from scripts.create_org import create
from tests.conftest import make_tenant


def answers(**changes) -> dict:
    data = {
        "name": "Acme Trading", "subdomain": "acme", "pbx_host": "192.168.1.10", "pbx_port": 7777,
        "ami_username": "keevah", "ami_password": "s3cret&|\\", "ai_persona_prompt": "You are the receptionist.",
        "ai_fallback_extension": "100", "department_extensions": {"billing": "1001"}, "time_zone": "Asia/Dubai",
        "asterisk_trunk": "acme-pbx", "asterisk_context": "from-acme",
    }
    return {**data, **changes}


def test_creates_the_organisation_with_its_wiring_and_an_audit_line(db):
    tenant_id, created = create(db, answers())

    assert created
    tenant = db.get(Tenant, tenant_id)
    assert (tenant.name, tenant.pbx_port, tenant.time_zone) == ("Acme Trading", 7777, "Asia/Dubai")
    assert (tenant.asterisk_trunk, tenant.asterisk_context) == ("acme-pbx", "from-acme")
    assert tenant.department_extensions == {"billing": "1001"}
    assert decrypt_value(tenant.ami_password_enc) == "s3cret&|\\"
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "tenant.created"))
    assert event.tenant_id == tenant_id and event.actor_id is None
    assert event.details == {"name": "Acme Trading", "subdomain": "acme", "by": "server command"}


def test_an_existing_subdomain_is_left_as_it_is(db):
    first, _ = create(db, answers())

    again, created = create(db, answers(name="Renamed", pbx_host="10.0.0.9"))

    assert (again, created) == (first, False)
    assert db.get(Tenant, first).name == "Acme Trading"
    assert len(db.scalars(select(Tenant)).all()) == 1


def test_wiring_is_optional(db):
    tenant_id, _ = create(db, answers(asterisk_trunk="", asterisk_context=None))

    tenant = db.get(Tenant, tenant_id)
    assert (tenant.asterisk_trunk, tenant.asterisk_context) == (None, None)


@pytest.mark.parametrize("changes, field", [
    ({"subdomain": "Acme Ltd"}, "subdomain"),
    ({"ai_fallback_extension": "100; Hangup"}, "ai_fallback_extension"),
    ({"time_zone": "Mars/Olympus"}, "time_zone"),
    ({"asterisk_trunk": "acme pbx"}, "asterisk_trunk"),
    ({"unknown": 1}, "unknown"),
])
def test_bad_answers_are_refused_in_plain_words(db, changes, field):
    with pytest.raises(ValueError, match=field):
        create(db, answers(**changes))
    assert db.scalars(select(Tenant)).all() == []


def test_a_trunk_another_organisation_uses_is_refused(db):
    other = make_tenant(db, name="Globex", subdomain="globex")
    other.asterisk_trunk = "acme-pbx"
    db.commit()

    with pytest.raises(ValueError, match="already uses acme-pbx"):
        create(db, answers())
