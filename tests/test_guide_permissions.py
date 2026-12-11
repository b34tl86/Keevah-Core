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


def test_ask_for_help_says_it_includes_about_keevah_on_the_roles_page_and_in_extra_access():
    """Ticking Ask for help on a role ticks About Keevah when saved (with_implied): the Roles page says so, in the same
    words as the extra access hint on Settings → Members (frontend/src/features/members/api.ts)."""
    from backend.permissions import CAP_INFO

    assert CAP_INFO[Cap.GUIDE_ASK].explanation == (
        "Ask questions about using Keevah and get answers from its manuals. Questions are sent to Google's Gemini. "
        "Includes About Keevah.")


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


def _roles_events(db):
    return db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated").order_by(AuditEvent.id)).all()


def test_backfill_changes_exactly_the_custom_roles_missing_one_across_tenants(db, tenant):
    from backend.services import roles
    from tests.conftest import make_tenant

    other = make_tenant(db, name="Other Corp", subdomain="other")
    neither = custom_role(db, tenant, "Neither", Cap.CALLS_VIEW)
    only_view = custom_role(db, tenant, "Only view", Cap.CALLS_VIEW, Cap.GUIDE_VIEW)
    only_ask = custom_role(db, other, "Only ask", Cap.GUIDE_ASK)
    both = custom_role(db, other, "Both", Cap.CALLS_VIEW, Cap.GUIDE_VIEW, Cap.GUIDE_ASK)
    builtin = roles.ensure_builtins(db)["staff"]
    builtin.caps = ["calls.view"]  # a built-in row that lacks them: only the code's table gives built-ins their caps
    db.commit()

    guide_caps_backfill.backfill(db)
    db.expire_all()

    assert sorted(db.get(Role, neither.id).caps) == ["calls.view", "guide.ask", "guide.view"]
    assert sorted(db.get(Role, only_view.id).caps) == ["calls.view", "guide.ask", "guide.view"]
    assert sorted(db.get(Role, only_ask.id).caps) == ["guide.ask", "guide.view"]
    assert sorted(db.get(Role, both.id).caps) == ["calls.view", "guide.ask", "guide.view"]
    assert db.get(Role, builtin.id).caps == ["calls.view"]
    events = _roles_events(db)
    assert [e.target_id for e in events] == [str(neither.id), str(only_view.id), str(only_ask.id)]
    assert db.get(Role, both.id).updated_at is None


def test_backfill_audit_details(db, tenant):
    role = custom_role(db, tenant, "Front desk", Cap.CALLS_VIEW, Cap.GUIDE_VIEW)
    guide_caps_backfill.backfill(db)
    event = _roles_events(db)[0]
    assert event.actor_id is None and event.tenant_id == tenant.id
    assert event.target_type == "role" and event.target_id == str(role.id)
    assert event.details["name"] == "Front desk"
    assert event.details["note"].startswith("upgrade")
    assert event.details["caps"] == {"before": ["calls.view", "guide.view"],
                                     "after": ["calls.view", "guide.ask", "guide.view"]}


def test_backfill_rolls_back_the_first_role_when_the_second_fails(db, tenant):
    first = custom_role(db, tenant, "First", Cap.CALLS_VIEW)
    second = custom_role(db, tenant, "Second", Cap.CALLS_VIEW)
    real = guide_caps_backfill.audit_service.record
    calls = []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*a, **kw)

    with patch("backend.services.guide_caps_backfill.audit_service.record", side_effect=flaky):
        with pytest.raises(RuntimeError):
            guide_caps_backfill.backfill(db)
    db.expire_all()
    assert len(calls) == 2
    assert db.get(Role, first.id).caps == ["calls.view"] and db.get(Role, second.id).caps == ["calls.view"]
    assert db.get(SystemSetting, guide_caps_backfill.FLAG) is None
    assert _roles_events(db) == []


def test_department_limited_staff_still_hold_both_guide_caps(app, db, tenant):
    from fastapi.testclient import TestClient

    from tests.conftest import authenticate, make_member

    person = make_member(db, tenant, "limited@test.com", "staff", departments=["billing"])
    me = authenticate(TestClient(app), person).get("/auth/me").json()
    assert {"guide.view", "guide.ask"} <= set(me["active"]["capabilities"])


def test_an_extra_guide_ask_grants_guide_view(db):
    from backend.permissions import Access, RoleSpec, effective_caps

    role = RoleSpec(id=99, key=None, name="Bare", caps=frozenset({Cap.CALLS_VIEW}))
    caps = effective_caps(role, Access(True, False, None, frozenset({Cap.GUIDE_ASK})))
    assert BOTH <= caps
