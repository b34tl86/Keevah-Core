"""The members API: who may give and change which role (the grant table), switches, departments, the last Owner,
invites to new and existing accounts, and account stewards."""
import threading

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.database import Base
from backend.models import AuditEvent, MemberRole, Membership, User, UserRole
from backend.permissions import NO_DEPARTMENTS
from backend.schemas.member import MemberUpdate
from backend.services import memberships
from backend.services.auth_service import verify_password
from backend.services.memberships import (
    ALREADY_INVITED,
    ALREADY_MEMBER,
    CANNOT_GRANT,
    CANNOT_MANAGE,
    EXISTING_ACCOUNT,
    LAST_OWNER,
    OPERATOR_EMAIL,
    SELF_CHANGE,
    STEWARDS_ONLY,
    update_member,
)
from backend.services.scope import resolve_scope
from tests.conftest import DEFAULT_PASSWORD, make_member, make_tenant, make_user

H = {"X-CSRF-Token": "test-csrf-token"}


def members(tenant) -> str:
    return f"/api/tenants/{tenant.id}/members"


def invitee(role: str, email: str = "new@example.com", **more) -> dict:
    return {"email": email, "full_name": "Ana Kaya", "role": role, **more}


def membership(db, user, tenant) -> Membership:
    db.expire_all()
    return db.scalars(select(Membership).where(Membership.user_id == user.id,
                                               Membership.tenant_id == tenant.id)).one()


def last_audit(db, action) -> AuditEvent:
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


def switches(body: dict) -> tuple:
    return body["can_read_transcripts"], body["can_export"], body["departments"]


@pytest.fixture
def elsewhere(db, bluebay) -> User:
    """Someone who already signs in to Bluebay (an address the API accepts)."""
    return make_member(db, bluebay, "sam.elsewhere@example.com", MemberRole.admin)


@pytest.mark.parametrize(("actor", "role", "status"), [
    ("owner", "owner", 201), ("admin", "owner", 403), ("admin", "admin", 201), ("manager", "staff", 403),
    ("staff", "staff", 403), ("super_admin", "owner", 201)])
def test_the_grant_table(actor, role, status, clients, tenant, invites_on):
    assert clients[actor].post(members(tenant), json=invitee(role), headers=H).status_code == status


def test_admins_manage_other_admins_but_not_owners(admin_client, tenant, owner, other_admin):
    resp = admin_client.put(f"{members(tenant)}/{owner.id}", json={"is_active": False}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (403, CANNOT_MANAGE)
    assert admin_client.put(f"{members(tenant)}/{other_admin.id}", json={"is_active": False}, headers=H).status_code == 200


def test_a_role_change_needs_both_manage_and_grant(admin_client, tenant, staff):
    resp = admin_client.put(f"{members(tenant)}/{staff.id}", json={"role": "owner"}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (403, CANNOT_GRANT)


def test_nobody_changes_themselves(owner_client, tenant, owner):
    assert owner_client.put(f"{members(tenant)}/{owner.id}", json={"role": "admin"}, headers=H).status_code == 400
    resp = owner_client.delete(f"{members(tenant)}/{owner.id}", headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (400, SELF_CHANGE)


@pytest.mark.parametrize("change", [{"role": "admin"}, {"is_active": False}, "remove"])
def test_the_last_owner_cannot_go(change, super_admin_client, tenant, owner):
    url = f"{members(tenant)}/{owner.id}"
    resp = (super_admin_client.delete(url, headers=H) if change == "remove"
            else super_admin_client.put(url, json=change, headers=H))
    assert (resp.status_code, resp.json()["detail"]) == (409, LAST_OWNER)


def test_two_owners_demoting_each_other_at_once_one_is_refused(tmp_path):
    """A file database, two sessions in two threads: each demotes the other Owner. One wins, one is refused."""
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 15})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as db:
        tenant = make_tenant(db)
        ids = [make_member(db, tenant, f"o{i}@test.com", MemberRole.owner).id for i in (1, 2)]
        tenant_id = tenant.id
    outcomes, barrier = [], threading.Barrier(2)

    def demote(actor_id: int, target_id: int) -> None:
        with Session() as db:
            scope = resolve_scope(db, db.get(User, actor_id), tenant_id)
            target = db.scalars(select(Membership).where(Membership.user_id == target_id)).one()
            barrier.wait()
            try:
                update_member(db, scope, target, MemberUpdate(role=MemberRole.admin))
                outcomes.append(200)
            except HTTPException as e:
                db.rollback()
                outcomes.append(e.status_code)

    threads = [threading.Thread(target=demote, args=(ids[0], ids[1])),
               threading.Thread(target=demote, args=(ids[1], ids[0]))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == [200, 409]


def test_owner_and_admin_switches_are_always_full(owner_client, tenant, staff):
    body = owner_client.put(f"{members(tenant)}/{staff.id}",
                            json={"role": "admin", "can_export": False, "departments": ["support"]}, headers=H).json()
    assert (body["can_export"], body["departments"]) == (True, None)


def test_new_people_get_their_roles_default_switches(owner_client, tenant, invites_on):
    staff = owner_client.post(members(tenant), json=invitee("staff"), headers=H).json()
    manager = owner_client.post(members(tenant), json=invitee("manager", "m@example.com"), headers=H).json()
    assert switches(staff) == (True, False, None) and switches(manager) == (True, True, None)


def test_departments_must_be_the_organisations(owner_client, tenant, staff):
    url = f"{members(tenant)}/{staff.id}"
    assert owner_client.put(url, json={"departments": ["sales"]}, headers=H).json()["detail"] == (
        "There's no department called sales.")
    assert owner_client.put(url, json={"departments": []}, headers=H).json()["detail"] == NO_DEPARTMENTS


def test_inviting_an_existing_account_adds_a_pending_membership(owner_client, db, tenant, invites_on, elsewhere):
    body = owner_client.post(members(tenant), json=invitee("staff", email=elsewhere.email), headers=H).json()
    assert (body["user_id"], body["invite_status"]) == (elsewhere.id, "pending")
    assert invites_on[-1]["subject"].startswith("You've been added to Test Corp")
    db.expire_all()
    assert verify_password(DEFAULT_PASSWORD, db.get(User, elsewhere.id).hashed_password)  # never changed


def test_existing_account_errors(owner_client, tenant, invites_on, elsewhere, super_admin, staff):
    def post(body):
        return owner_client.post(members(tenant), json=body, headers=H)

    resp = post(invitee("staff", email=elsewhere.email, invite=False, password="N3w!Passw0rd-x"))
    assert (resp.status_code, resp.json()["detail"]) == (409, EXISTING_ACCOUNT)
    resp = post(invitee("staff", email=super_admin.email))
    assert (resp.status_code, resp.json()["detail"]) == (422, OPERATOR_EMAIL)
    resp = post(invitee("staff", email=staff.email))
    assert (resp.status_code, resp.json()["detail"]) == (409, ALREADY_MEMBER)
    post(invitee("staff", email="twice@example.com"))
    assert post(invitee("staff", email="twice@example.com")).json()["detail"] == ALREADY_INVITED


def test_a_new_account_needs_a_password_or_an_invite(owner_client, tenant):
    resp = owner_client.post(members(tenant), json=invitee("staff", invite=False), headers=H)
    assert resp.status_code == 422 and resp.json()["detail"][0]["loc"] == ["body", "password"]


def test_an_operator_adds_an_existing_account_directly(super_admin_client, tenant, elsewhere, no_mail_server):
    body = super_admin_client.post(members(tenant), json=invitee("staff", email=elsewhere.email, invite=False),
                                   headers=H).json()
    assert body["invite_status"] is None and body["user_id"] == elsewhere.id


def test_removing_a_pending_invite_deletes_the_account_it_created_unless_it_belongs_elsewhere(
        owner_client, db, tenant, invites_on, elsewhere):
    new = owner_client.post(members(tenant), json=invitee("staff", email="new@example.com"), headers=H).json()
    joined = owner_client.post(members(tenant), json=invitee("staff", email=elsewhere.email), headers=H).json()
    owner_client.delete(f"{members(tenant)}/{new['user_id']}", headers=H)
    owner_client.delete(f"{members(tenant)}/{joined['user_id']}", headers=H)
    db.expire_all()
    assert db.get(User, new["user_id"]) is None and db.get(User, elsewhere.id) is not None
    assert last_audit(db, "user.invite_cancelled").tenant_id == tenant.id


def test_removing_a_member_keeps_their_account(owner_client, db, tenant, staff):
    assert owner_client.delete(f"{members(tenant)}/{staff.id}", headers=H).status_code == 204
    db.expire_all()
    assert db.get(User, staff.id) is not None and last_audit(db, "user.removed").actor_role == "owner"


def test_account_stewards(owner_client, super_admin_client, tenant, staff, shared_staff):
    def get(person):
        return owner_client.get(f"{members(tenant)}/{person.id}").json()

    assert get(staff)["can_edit_account"] is True
    assert get(shared_staff)["shared_account"] is True and get(shared_staff)["can_edit_account"] is False
    url = f"{members(tenant)}/{shared_staff.id}/account"
    resp = owner_client.put(url, json={"full_name": "X"}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (403, STEWARDS_ONLY)
    assert owner_client.post(f"{members(tenant)}/{shared_staff.id}/two-step/reset", headers=H).status_code == 403
    assert super_admin_client.put(url, json={"full_name": "X"}, headers=H).status_code == 200


def test_a_steward_changes_a_members_sign_in_details(owner_client, db, tenant, staff, mail_server):
    url = f"{members(tenant)}/{staff.id}/account"
    body = owner_client.put(url, json={"email": "sam@example.com", "password": "Br4nd!NewPassw0rd"},
                            headers=H).json()
    assert body["email"] == "sam@example.com"
    assert last_audit(db, "user.password_reset").tenant_id == tenant.id


def test_member_out_never_names_other_organisations(owner_client, tenant, shared_staff):
    assert "Bluebay" not in owner_client.get(members(tenant)).text


def test_changes_are_audited_with_organisation_and_actor_role(owner_client, db, tenant, staff):
    owner_client.put(f"{members(tenant)}/{staff.id}", json={"role": "manager"}, headers=H)
    e = last_audit(db, "user.role_changed")
    assert (e.tenant_id, e.actor_role, e.details["email"], e.details["from"], e.details["to"]) == (
        tenant.id, "owner", staff.email, "Staff", "Manager")
    assert "settings.view" in e.details["caps"]["after"] and "settings.view" not in e.details["caps"]["before"]


def test_access_changes_are_audited_with_before_and_after(owner_client, db, tenant, staff):
    owner_client.put(f"{members(tenant)}/{staff.id}", json={"can_export": True, "departments": ["support"]},
                     headers=H)
    assert last_audit(db, "user.access_changed").details["changes"] == {
        "can_export": [False, True], "departments": [None, ["support"]]}


def test_the_list_includes_pending_and_switched_off_people(owner_client, tenant, pending, switched_off):
    rows = {m["email"]: m for m in owner_client.get(members(tenant)).json()}
    assert rows[pending.email]["invite_status"] == "pending" and rows[switched_off.email]["is_active"] is False


def test_invite_matches_an_existing_account_whatever_the_capitals(owner_client, db, tenant, bluebay, invites_on):
    """Review Focus 3: no second account and no "already exists"."""
    ana = make_member(db, bluebay, "ana.kaya@example.com", MemberRole.staff)
    users_before = db.query(User).count()
    body = owner_client.post(members(tenant), json=invitee("staff", email="Ana.Kaya@Example.COM"),
                             headers=H).json()
    assert body["user_id"] == ana.id and body["invite_status"] == "pending"
    assert db.query(User).count() == users_before


def test_a_stale_department_name_never_blocks_saving_other_switches(owner_client, db, tenant, staff):
    """Review Focus 4: limited to "sales", a department the organisation no longer has."""
    membership(db, staff, tenant).departments = ["sales"]
    db.commit()
    body = owner_client.put(f"{members(tenant)}/{staff.id}", json={"can_export": True}, headers=H).json()
    assert (body["can_export"], body["departments"]) == (True, ["sales"])


def test_switching_a_member_off_ends_their_access_here_only(owner_client, app, db, tenant, shared_staff, bluebay):
    from fastapi.testclient import TestClient

    from tests.conftest import authenticate

    owner_client.put(f"{members(tenant)}/{shared_staff.id}", json={"is_active": False}, headers=H)
    theirs = authenticate(TestClient(app), shared_staff)
    assert theirs.get(f"/api/call-logs?tenant_id={tenant.id}").status_code == 404
    assert theirs.get(f"/api/call-logs?tenant_id={bluebay.id}").status_code == 200


def test_a_member_cannot_be_found_in_another_organisation(owner_client, tenant, elsewhere):
    assert owner_client.get(f"{members(tenant)}/{elsewhere.id}").status_code == 404


def test_old_style_admin_accounts_are_managed_like_any_admin(owner_client, db, tenant):
    legacy = make_user(db, "legacy.admin@test.com", UserRole.admin, tenant)
    resp = owner_client.put(f"{members(tenant)}/{legacy.id}", json={"role": "staff"}, headers=H)
    assert resp.status_code == 200 and resp.json()["role"] == "staff"


def test_services_check_the_grant_table_too(db, tenant, manager, staff):
    scope = resolve_scope(db, manager, tenant.id)
    with pytest.raises(HTTPException) as e:
        memberships.update_member(db, scope, membership(db, staff, tenant), MemberUpdate(can_export=True))
    assert e.value.status_code == 403
