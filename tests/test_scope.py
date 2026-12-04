import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.dependencies import (
    ADMIN_ROLES,
    ALL_ROLES,
    SUPER_ADMIN_ONLY,
    get_current_user,
    get_db,
    org_scope,
    platform_operator,
    require_role,
)
from backend.models import MemberRole, Membership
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
from tests.conftest import add_membership, authenticate, make_member, make_tenant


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


def test_operator_inside_one_organisation_reads_on_its_clock(db, super_admin, harbourline):
    super_admin.time_zone = "Europe/London"  # their own zone doesn't matter once an organisation is in view
    s = resolve_scope(db, super_admin, harbourline.id)
    assert (s.tenant_id, s.zone.key) == (harbourline.id, "Asia/Dubai")


def test_operator_across_organisations_reads_in_their_own_zone_or_utc(db, super_admin):
    assert resolve_scope(db, super_admin, None, allow_platform=True).zone.key == "UTC"
    super_admin.time_zone = "Asia/Tokyo"
    assert resolve_scope(db, super_admin, None, allow_platform=True).zone.key == "Asia/Tokyo"


@pytest.mark.parametrize("state", ["not_member", "switched_off", "pending", "organisation_off", "account_off"])
def test_member_naming_an_organisation_they_cannot_use_gets_404(db, state, harbourline, person):
    who = person(state)
    user, target = who if isinstance(who, tuple) else (who, harbourline)
    assert status_of(lambda: resolve_scope(db, user, target.id)) == (404, ORG_NOT_FOUND)


def test_member_scope_carries_role_caps_departments_and_zone(db, limited_staff, harbourline):
    s = resolve_scope(db, limited_staff, harbourline.id)
    assert (s.role.key, s.actor_role, s.departments, Cap.CALLS_EXPORT in s.caps, s.zone.key) == (
        MemberRole.staff.value, "staff", frozenset({"support"}), False, "Asia/Dubai")


def test_member_naming_none_with_one_usable_membership_gets_it(db, ana, harbourline):
    assert resolve_scope(db, ana, None).tenant_id == harbourline.id


def test_member_naming_none_with_two_must_choose(db, two_org_person):
    assert status_of(lambda: resolve_scope(db, two_org_person, None)) == (422, CHOOSE_ORGANISATION)


def test_member_with_nothing_usable_gets_403(db, pending_only):
    assert status_of(lambda: resolve_scope(db, pending_only, None)) == (403, NO_ORGANISATION)


def test_member_whose_account_is_off_naming_none_gets_403(db, ana):
    ana.is_active = False  # the login itself switched off; the membership is still on
    db.commit()
    assert status_of(lambda: resolve_scope(db, ana, None)) == (403, NO_ORGANISATION)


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


def test_me_scope_falls_back_to_the_first_usable_membership_when_the_one_asked_for_is_unusable(
        db, two_org_person, harbourline, bluebay):
    there = db.scalars(select(Membership).where(Membership.user_id == two_org_person.id,
                                                Membership.tenant_id == bluebay.id)).one()
    there.is_active = False  # Bluebay, first by name, switched dana off
    db.commit()
    assert me_scope(db, two_org_person, bluebay.id).tenant_id == harbourline.id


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

    # The old guard, now a shim over the scope.
    @app.get("/legacy/admins/{tenant_id}")
    def legacy_admins(request: Request, u=Depends(require_role(ADMIN_ROLES))):
        return {"user_id": u.id, "recorded": request.state.user_id}

    @app.get("/legacy/everyone")
    def legacy_everyone(request: Request, u=Depends(require_role(ALL_ROLES))):
        return {"user_id": u.id, "recorded": request.state.user_id}

    @app.get("/legacy/operators")
    def legacy_operators(u=Depends(require_role(SUPER_ADMIN_ONLY))):
        return {"user_id": u.id}

    return TestClient(app)


def test_org_scope_binds_path_or_query_and_records_the_person(db, engine, ana, harbourline):
    client = small_app_client(engine, ana)
    assert client.get(f"/t/{harbourline.id}").json() == client.get(f"/q?tenant_id={harbourline.id}").json() == {
        "tenant_id": harbourline.id, "user_id": ana.id}
    assert client.get("/q?tenant_id=").json()["tenant_id"] == harbourline.id   # blank means none


def test_platform_operator_refuses_members(db, engine, ana, super_admin):
    assert small_app_client(engine, ana).get("/platform").status_code == 403
    assert small_app_client(engine, super_admin).get("/platform").status_code == 200


# ------------------------------------------------------------------ the old guard (require_role), now a shim


def answer(resp) -> tuple[int, object]:
    return resp.status_code, resp.json().get("detail", resp.json())


def test_the_old_guard_checks_the_role_held_in_the_organisation_named(db, engine, two_org_person, harbourline, bluebay):
    """The old route bodies serve the account's own organisation (user.tenant_id), so the shim lets a member through
    only there. Any other organisation, even one they belong to, is 404 until those routes move onto the scope."""
    dana = small_app_client(engine, two_org_person)  # Owner of Harbourline (her account's own), Staff of Bluebay
    me = {"user_id": two_org_person.id, "recorded": two_org_person.id}
    assert answer(dana.get(f"/legacy/admins/{harbourline.id}")) == (200, me)
    assert answer(dana.get(f"/legacy/admins/{bluebay.id}")) == (404, ORG_NOT_FOUND)
    assert answer(dana.get(f"/legacy/everyone?tenant_id={bluebay.id}")) == (404, ORG_NOT_FOUND)
    assert answer(dana.get("/legacy/everyone")) == (422, CHOOSE_ORGANISATION)  # two organisations: name one
    assert answer(dana.get("/legacy/everyone?tenant_id=")) == (422, CHOOSE_ORGANISATION)  # blank means none
    assert answer(dana.get("/legacy/everyone?tenant_id=999")) == (404, ORG_NOT_FOUND)


def test_the_old_guard_wants_a_number(db, engine, ana):
    client = small_app_client(engine, ana)
    for path in ("/legacy/admins/abc", "/legacy/everyone?tenant_id=abc", "/legacy/everyone?tenant_id=1.5"):
        assert answer(client.get(path)) == (422, "tenant_id must be a number"), path


def test_the_old_guard_refuses_members_on_operator_routes_without_resolving_a_scope(db, engine, two_org_person):
    # Two organisations and none named would be 422 "Choose an organisation" if a scope were resolved.
    assert answer(small_app_client(engine, two_org_person).get("/legacy/operators")) == (403, "Insufficient permissions")


def test_the_old_guard_lets_operators_through_without_a_scope(db, engine, super_admin):
    operator = small_app_client(engine, super_admin)
    assert operator.get("/legacy/admins/999").status_code == 200  # the route itself decides about the organisation
    assert operator.get("/legacy/everyone").json()["recorded"] == super_admin.id
    assert operator.get("/legacy/operators").status_code == 200


def test_naming_another_organisation_is_404(outsider_client, tenant):
    resp = outsider_client.get(f"/api/call-logs?tenant_id={tenant.id}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")


def test_naming_no_organisation_gives_a_member_their_own(outsider_client, bluebay):
    assert outsider_client.get("/api/call-logs").status_code == 200


def test_the_old_guard_checks_the_role_held_at_home(db, engine, tenant, bluebay):
    ana = make_member(db, tenant, "ana@test.com", MemberRole.staff)  # Staff at home, Admin of Bluebay
    add_membership(db, ana, bluebay, MemberRole.admin)
    assert answer(small_app_client(engine, ana).get(f"/legacy/admins/{tenant.id}")) == (403, "Insufficient permissions")


# The reviewer's probes: Admin elsewhere must never reach the home organisation through the old routes.


@pytest.fixture
def ana_admin_elsewhere(db, app, tenant, bluebay):
    """Staff of `tenant` (her account's own organisation), Admin of Bluebay; signed in."""
    ana = make_member(db, tenant, "ana@test.com", MemberRole.staff)
    add_membership(db, ana, bluebay, MemberRole.admin)
    return authenticate(TestClient(app), ana)


def test_admin_elsewhere_cannot_list_the_home_organisations_people(ana_admin_elsewhere, admin, tenant):
    """Admin of Bluebay, Staff at home: the home organisation's people are members.view there, which Staff lack."""
    assert ana_admin_elsewhere.get(f"/api/tenants/{tenant.id}/members").status_code == 403
    assert "admin@test.com" not in ana_admin_elsewhere.get("/api/users").text  # operators only: 403


def test_admin_elsewhere_cannot_rename_the_home_organisations_admin(ana_admin_elsewhere, db, admin, bluebay):
    resp = ana_admin_elsewhere.put(f"/api/tenants/{bluebay.id}/members/{admin.id}/account",
                                   json={"full_name": "Renamed"}, headers={"X-CSRF-Token": "test-csrf-token"})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Member not found")
    db.expire_all()
    assert admin.full_name == "Admin"


def test_switched_off_at_home_reads_nothing_of_home_through_another_organisation(db, app, tenant, bluebay):
    ana = make_member(db, tenant, "ana@test.com", MemberRole.staff, is_active=False)  # switched off at home
    add_membership(db, ana, bluebay, MemberRole.staff)
    client = authenticate(TestClient(app), ana)
    there = client.get(f"/api/dashboard?tenant_id={bluebay.id}")
    assert there.status_code == 200 and [r["id"] for r in there.json()["board"]] == [bluebay.id]  # Bluebay's only
    home = client.get(f"/api/dashboard?tenant_id={tenant.id}")
    assert (home.status_code, home.json()["detail"]) == (404, ORG_NOT_FOUND)


def test_a_member_account_with_no_organisation_of_its_own_still_works(db, app, tenant, super_admin):
    """New accounts carry no organisation of their own: access comes from memberships alone."""
    ana = make_member(db, tenant, "ana@test.com", MemberRole.admin)
    ana.tenant_id = None
    db.commit()
    client = authenticate(TestClient(app), ana)
    assert client.get("/api/users").status_code == 403  # never the operators' list
    assert [m["email"] for m in client.get(f"/api/tenants/{tenant.id}/members").json()] == ["ana@test.com"]
