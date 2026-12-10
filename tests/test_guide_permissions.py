"""About Keevah and Ask for help have their own permissions: every built-in role holds both, ask implies view,
either can be given to one person, and custom roles get both once on upgrade."""
from unittest.mock import patch

import pytest
from sqlalchemy import select

from backend.models import AuditEvent, Role, SystemSetting
from backend.permissions import PERSON_GRANTABLE, ROLE_CAPS, Cap, with_implied
from backend.services import guide_caps_backfill

BOTH = {Cap.GUIDE_VIEW, Cap.GUIDE_ASK}


def custom_role(db, tenant, name, *caps):
    role = Role(tenant_id=tenant.id, name=name, description="", caps=sorted(c.value for c in caps), is_builtin=False)
    db.add(role)
    db.commit()
    return role


@pytest.mark.parametrize("key", ["owner", "admin", "manager", "receptionist", "staff"])
def test_builtin_roles_hold_both_guide_caps(key):
    assert BOTH <= ROLE_CAPS[key]


def test_guide_ask_implies_guide_view():
    assert Cap.GUIDE_VIEW in with_implied({Cap.GUIDE_ASK})


def test_both_are_person_grantable():
    assert BOTH <= set(PERSON_GRANTABLE)


def test_backfill_adds_both_to_every_custom_role_once(db, tenant):
    role = custom_role(db, tenant, "Plain", Cap.CALLS_VIEW)
    guide_caps_backfill.backfill(db)
    db.expire_all()
    assert sorted(db.get(Role, role.id).caps) == ["calls.view", "guide.ask", "guide.view"]
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated")).one()
    assert event.actor_id is None and event.target_id == str(role.id)
    assert event.details["note"].startswith("upgrade")
    guide_caps_backfill.backfill(db)  # second run changes nothing
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated")).all()) == 1
    # once the flag is set, a role that dropped them stays without
    role = db.get(Role, role.id)
    role.caps = ["calls.view"]
    db.commit()
    guide_caps_backfill.backfill(db)
    db.expire_all()
    assert db.get(Role, role.id).caps == ["calls.view"]


def test_backfill_failure_leaves_nothing(db, tenant):
    role = custom_role(db, tenant, "Plain", Cap.CALLS_VIEW)
    with patch("backend.services.guide_caps_backfill.audit_service.record", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            guide_caps_backfill.backfill(db)
    db.expire_all()
    assert db.get(Role, role.id).caps == ["calls.view"]
    assert db.get(SystemSetting, guide_caps_backfill.FLAG) is None
