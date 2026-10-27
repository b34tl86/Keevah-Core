import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from backend.dependencies import get_current_user, get_db, org_scope, platform_operator
from backend.models import MemberRole
from backend.permissions import Cap
from backend.services import scope
from backend.services.scope import (
    CHOOSE_ORGANISATION,
    NO_ORGANISATION,
    ORG_NOT_FOUND,
    me_scope,
    resolve_scope,
    usable_memberships,
)
from tests.conftest import add_membership, make_member, make_tenant


@pytest.fixture
def ana(db, harbourline):
    return make_member(db, harbourline, "ana@harbourline.test", MemberRole.owner)


@pytest.fixture
def limited_staff(db, harbourline):
    return make_member(db, harbourline, "lee@harbourline.test", MemberRole.staff, departments=["support"])


@pytest.fixture
def pending_only(db, harbourline):
    return make_member(db, harbourline, "pat@harbourline.test", MemberRole.staff, accepted=False)


@pytest.fixture
def off_tenant(db):
    t = make_tenant(db, "Dormant Works", "dormant")
    t.is_active = False
    db.commit()
    return t


@pytest.fixture
def person(db, harbourline, bluebay, off_tenant):
    """A member whose standing in `harbourline` is the given state."""
    def build(state):
        email = f"{state}@harbourline.test"
        if state == "not_member":
            return make_member(db, bluebay, email, MemberRole.staff)
        if state == "switched_off":
            return make_member(db, harbourline, email, MemberRole.staff, is_active=False)
        if state == "pending":
            return make_member(db, harbourline, email, MemberRole.staff, accepted=False)
        if state == "organisation_off":
            u = make_member(db, off_tenant, email, MemberRole.staff)
            add_membership(db, u, harbourline, MemberRole.staff)
            return u, off_tenant
        u = make_member(db, harbourline, email, MemberRole.staff)
        u.is_active = False
        db.commit()
        return u
    return build


def status_of(call) -> tuple[int, str]:
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, caught.value.detail


def refuse_403(db, membership):
    raise HTTPException(403, "Insufficient permissions")


def test_operator_naming_no_organisation_gets_the_platform_scope_where_allowed(db, super_admin):
    s = resolve_scope(db, super_admin, None, allow_platform=True)
    assert (s.tenant, s.role, s.caps, s.departments, s.actor_role, s.zone.key) == (
        None, None, frozenset(Cap), None, "super_admin", "UTC")


def test_operator_elsewhere_must_choose(db, super_admin):
    assert status_of(lambda: resolve_scope(db, super_admin, None)) == (422, CHOOSE_ORGANISATION)


def test_operator_naming_an_unknown_organisation(db, super_admin):
    assert status_of(lambda: resolve_scope(db, super_admin, 999)) == (404, ORG_NOT_FOUND)


def test_operator_may_open_a_switched_off_organisation(db, super_admin, off_tenant):
    assert resolve_scope(db, super_admin, off_tenant.id).tenant_id == off_tenant.id


@pytest.mark.parametrize("state", ["not_member", "switched_off", "pending", "organisation_off", "account_off"])
def test_member_naming_an_organisation_they_cannot_use_gets_404(db, state, harbourline, person):
    who = person(state)
    user, target = who if isinstance(who, tuple) else (who, harbourline)
    assert status_of(lambda: resolve_scope(db, user, target.id)) == (404, ORG_NOT_FOUND)


def test_member_scope_carries_role_caps_departments_and_zone(db, limited_staff, harbourline):
    s = resolve_scope(db, limited_staff, harbourline.id)
    assert (s.role, s.departments, Cap.CALLS_EXPORT in s.caps, s.zone.key) == (
        MemberRole.staff, frozenset({"support"}), False, "Asia/Dubai")


def test_member_naming_none_with_one_usable_membership_gets_it(db, ana, harbourline):
    assert resolve_scope(db, ana, None).tenant_id == harbourline.id


def test_member_naming_none_with_two_must_choose(db, two_org_person):
    assert status_of(lambda: resolve_scope(db, two_org_person, None)) == (422, CHOOSE_ORGANISATION)


def test_member_with_nothing_usable_gets_403(db, pending_only):
    assert status_of(lambda: resolve_scope(db, pending_only, None)) == (403, NO_ORGANISATION)


def test_org_gate_runs_for_member_scopes(db, ana, harbourline, monkeypatch):
    monkeypatch.setattr(scope, "_org_gate", refuse_403)
    assert status_of(lambda: resolve_scope(db, ana, harbourline.id))[0] == 403


def test_require_refuses_a_missing_capability(db, limited_staff, harbourline):
    s = resolve_scope(db, limited_staff, harbourline.id)
    assert status_of(lambda: s.require(Cap.AUDIT_VIEW)) == (403, "Insufficient permissions")


def test_usable_memberships_are_ordered_by_organisation_name(db, two_org_person):
    assert [m.tenant.name for m in usable_memberships(db, two_org_person)] == ["Bluebay Clinic", "Harbourline Logistics"]


def test_me_scope_never_raises(db, super_admin, two_org_person, bluebay):
    assert me_scope(db, two_org_person, 999).tenant.name == "Bluebay Clinic"
    assert me_scope(db, super_admin, None) is None and me_scope(db, super_admin, 999) is None
    assert me_scope(db, super_admin, bluebay.id).tenant_id == bluebay.id


def small_app_client(engine, user):
    from sqlalchemy.orm import sessionmaker

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app = FastAPI()

    def _db():
        with Session() as s:
            yield s

    def _user():
        with Session() as s:
            from backend.models import User
            return s.get(User, user.id)

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = _user

    @app.get("/t/{tenant_id}")
    def by_path(s=Depends(org_scope(Cap.CALLS_VIEW))):
        return {"tenant_id": s.tenant_id, "user_id": s.user.id}

    @app.get("/q")
    def by_query(request: Request, s=Depends(org_scope(Cap.CALLS_VIEW))):
        assert request.state.user_id == s.user.id
        return {"tenant_id": s.tenant_id, "user_id": s.user.id}

    @app.get("/platform")
    def platform(_=Depends(platform_operator)):
        return {}

    return TestClient(app)


def test_org_scope_binds_path_or_query_and_records_the_person(db, engine, ana, harbourline):
    client = small_app_client(engine, ana)
    assert client.get(f"/t/{harbourline.id}").json() == client.get(f"/q?tenant_id={harbourline.id}").json() == {
        "tenant_id": harbourline.id, "user_id": ana.id}
    assert client.get("/q?tenant_id=").json()["tenant_id"] == harbourline.id   # blank means none


def test_platform_operator_refuses_members(db, engine, ana, super_admin):
    assert small_app_client(engine, ana).get("/platform").status_code == 403
    assert small_app_client(engine, super_admin).get("/platform").status_code == 200
