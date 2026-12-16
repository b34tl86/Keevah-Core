"""Issue #17: roles as data, the Roles API and its safety rules, each person's extension, and Take call.

The security cases (Hunter): escalation by editing your own role, giving a role above your own, another
organisation's role id (404), deleting a role in use, demoting the last Owner, and giving permissions you don't hold.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, MemberRole, Membership, Role
from backend.permissions import CAP_INFO, ROLE_CAPS, Cap
from backend.services import roles, telephony_control
from backend.services.live_calls import registry
from tests.conftest import add_membership, authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
LIVE = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"


def q(tenant) -> dict:
    return {"tenant_id": tenant.id}


def custom_role(db, tenant, name: str, *caps: Cap) -> Role:
    role = Role(tenant_id=tenant.id, name=name, description="", caps=sorted(c.value for c in caps), is_builtin=False)
    db.add(role)
    db.commit()
    return role


def membership(db, user, tenant) -> Membership:
    db.expire_all()
    return db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant.id))


def last_audit(db, action) -> AuditEvent:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


LEAD_CAPS = (Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.MEMBERS_VIEW, Cap.MEMBERS_INVITE, Cap.MEMBERS_CHANGE_ROLE,
             Cap.ROLES_MANAGE)


@pytest.fixture
def lead_role(db, tenant) -> Role:
    """A custom role that manages people and roles, but holds little else."""
    return custom_role(db, tenant, "Team lead", *LEAD_CAPS)


@pytest.fixture
def lead(db, tenant, lead_role):
    return make_member(db, tenant, "lead@test.com", lead_role)


@pytest.fixture
def lead_client(app, lead):
    return authenticate(TestClient(app), lead)


@pytest.fixture
def receptionist(db, tenant):
    return make_member(db, tenant, "reception@test.com", "receptionist")


@pytest.fixture
def receptionist_client(app, receptionist):
    return authenticate(TestClient(app), receptionist)


# ------------------------------------------------------------------ roles as data


def test_the_built_ins_are_seeded_once_and_kept_in_step(db):
    first = roles.ensure_builtins(db)
    assert set(first) == {"owner", "admin", "manager", "receptionist", "staff"}
    first["staff"].caps = ["calls.view"]  # drifted: start-up puts it back
    again = roles.ensure_builtins(db)
    assert again["staff"].id == first["staff"].id
    assert again["staff"].caps == sorted(c.value for c in ROLE_CAPS["staff"])
    assert db.scalar(select(Role).where(Role.key == "staff")).id == first["staff"].id


def test_backfill_points_old_memberships_at_their_role_row(db, tenant):
    user = make_member(db, tenant, "old@test.com", MemberRole.manager)
    m = membership(db, user, tenant)
    m.role_id, m.role_ref = None, None
    db.commit()
    roles.backfill(db)
    m = membership(db, user, tenant)
    assert m.role_ref.key == "manager"


def test_receptionist_mirrors_staff_for_older_readers(db, tenant, receptionist):
    m = membership(db, receptionist, tenant)
    assert (m.role, m.role_ref.key) == (MemberRole.staff, "receptionist")


def test_the_permissions_list_is_grouped_and_explained(staff_client):
    groups = staff_client.get("/api/permissions").json()
    assert [g["label"] for g in groups] == ["Dashboard", "Live calls", "Call logs", "Messages", "Knowledge", "Contacts",
                                            "Reception", "People", "Reports", "Integrations", "Privacy", "Help"]
    listed = [p["key"] for g in groups for p in g["permissions"]]
    assert sorted(listed) == sorted(c.value for c in Cap) and len(listed) == len(CAP_INFO)
    assert all(p["explanation"] for g in groups for p in g["permissions"])


def test_the_roles_list(owner_client, db, tenant, staff, lead):
    body = owner_client.get("/api/roles", params=q(tenant)).json()
    assert [r["name"] for r in body] == ["Owner", "Admin", "Manager", "Receptionist", "Staff", "Team lead"]
    by_name = {r["name"]: r for r in body}
    assert by_name["Staff"]["is_builtin"] and by_name["Staff"]["member_count"] == 1
    assert by_name["Team lead"]["member_count"] == 1 and by_name["Team lead"]["can_edit"]
    assert not by_name["Owner"]["can_edit"] and by_name["Owner"]["can_assign"] and by_name["Owner"]["full_access"]
    assert by_name["Receptionist"]["defaults"] == {"can_read_transcripts": True, "can_export": False}


def test_staff_cant_read_or_change_roles(staff_client, tenant):
    assert staff_client.get("/api/roles", params=q(tenant)).status_code == 403
    assert staff_client.post("/api/roles", params=q(tenant), json={"name": "X", "caps": []},
                             headers=H).status_code == 403


# ------------------------------------------------------------------ creating, changing and deleting


def test_create_from_a_template(owner_client, db, tenant):
    caps = sorted(c.value for c in ROLE_CAPS["receptionist"])
    resp = owner_client.post("/api/roles", params=q(tenant), headers=H,
                             json={"name": "Front desk", "description": "Days only", "caps": caps})
    assert resp.status_code == 201
    body = resp.json()
    assert (body["name"], body["caps"], body["is_builtin"], body["key"]) == ("Front desk", caps, False, None)
    event = last_audit(db, "role.created")
    assert event.details["caps"] == {"before": [], "after": caps} and event.actor_role == "owner"


@pytest.mark.parametrize("name", ["Admin", "admin", "Team lead"])
def test_names_are_unique_in_the_organisation(owner_client, tenant, lead_role, name):
    resp = owner_client.post("/api/roles", params=q(tenant), headers=H, json={"name": name, "caps": []})
    assert resp.status_code == 409 and "already a role called" in resp.json()["detail"]


def test_an_unknown_permission_is_refused(owner_client, tenant):
    resp = owner_client.post("/api/roles", params=q(tenant), headers=H, json={"name": "X", "caps": ["platform.all"]})
    assert resp.status_code == 422


def test_built_ins_are_read_only(owner_client, db, tenant):
    staff_id = roles.builtin(db, "staff").id
    assert owner_client.patch(f"/api/roles/{staff_id}", params=q(tenant), headers=H,
                              json={"caps": ["calls.view"]}).status_code == 409
    assert owner_client.delete(f"/api/roles/{staff_id}", params=q(tenant), headers=H).status_code == 409


def test_duplicate_a_built_in(owner_client, db, tenant):
    staff_id = roles.builtin(db, "staff").id
    first = owner_client.post(f"/api/roles/{staff_id}/duplicate", params=q(tenant), headers=H).json()
    second = owner_client.post(f"/api/roles/{staff_id}/duplicate", params=q(tenant), headers=H).json()
    assert (first["name"], second["name"]) == ("Staff (copy)", "Staff (copy 2)")
    assert first["caps"] == sorted(c.value for c in ROLE_CAPS["staff"]) and not first["is_builtin"]


def test_edit_audits_before_and_after(owner_client, db, tenant, lead_role):
    resp = owner_client.patch(f"/api/roles/{lead_role.id}", params=q(tenant), headers=H,
                              json={"name": "Lead", "caps": ["calls.view"]})
    assert resp.status_code == 200 and resp.json()["caps"] == ["calls.view"]
    event = last_audit(db, "role.updated")
    assert event.details["caps"] == {"before": sorted(c.value for c in LEAD_CAPS), "after": ["calls.view"]}
    assert event.details["renamed"] == ["Team lead", "Lead"]


def test_a_change_applies_to_its_people_at_once(app, owner_client, db, tenant):
    role = custom_role(db, tenant, "Desk", Cap.DASHBOARD_VIEW)
    person = authenticate(TestClient(app), make_member(db, tenant, "desk@test.com", role))
    assert person.get("/auth/me").json()["active"]["capabilities"] == ["dashboard.view"]
    owner_client.patch(f"/api/roles/{role.id}", params=q(tenant), headers=H,
                       json={"caps": ["dashboard.view", "calls.view"]})
    me = person.get("/auth/me").json()["active"]
    assert me["capabilities"] == ["calls.view", "dashboard.view"]
    assert (me["role"], me["role_name"]) == ("custom", "Desk")


def test_a_role_in_use_cant_be_deleted(owner_client, db, tenant, lead_role, lead):
    resp = owner_client.delete(f"/api/roles/{lead_role.id}", params=q(tenant), headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == "Move its 1 person to another role first."
    make_member(db, tenant, "lead2@test.com", lead_role)
    resp = owner_client.delete(f"/api/roles/{lead_role.id}", params=q(tenant), headers=H)
    assert resp.json()["detail"] == "Move its 2 people to another role first."


def test_an_unused_role_is_deleted_and_audited(owner_client, db, tenant, lead_role):
    role_id = lead_role.id
    assert owner_client.delete(f"/api/roles/{role_id}", params=q(tenant), headers=H).status_code == 204
    db.expire_all()
    assert db.scalar(select(Role.id).where(Role.id == role_id)) is None
    assert last_audit(db, "role.deleted").details["caps"]["after"] == []


# ------------------------------------------------------------------ security (Hunter)


def test_escalation_by_editing_your_own_role(lead_client, db, tenant, lead_role):
    resp = lead_client.patch(f"/api/roles/{lead_role.id}", params=q(tenant), headers=H,
                             json={"caps": [c.value for c in LEAD_CAPS] + ["settings.view", "usage.view"]})
    assert resp.status_code == 403 and "Open settings" in resp.json()["detail"]
    db.refresh(lead_role)
    assert "settings.view" not in lead_role.caps


def test_creating_a_role_with_permissions_you_dont_hold(lead_client, tenant):
    resp = lead_client.post("/api/roles", params=q(tenant), headers=H,
                            json={"name": "Exporters", "caps": ["calls.view", "calls.export"]})
    assert resp.status_code == 403 and "Export call logs" in resp.json()["detail"]
    ok = lead_client.post("/api/roles", params=q(tenant), headers=H, json={"name": "Viewers", "caps": ["calls.view"]})
    assert ok.status_code == 201


def test_changing_or_deleting_a_role_with_more_than_yours(lead_client, db, tenant):
    bigger = custom_role(db, tenant, "Bigger", Cap.CALLS_VIEW, Cap.USAGE_VIEW)
    assert lead_client.patch(f"/api/roles/{bigger.id}", params=q(tenant), headers=H,
                             json={"caps": ["calls.view"]}).status_code == 403
    assert lead_client.delete(f"/api/roles/{bigger.id}", params=q(tenant), headers=H).status_code == 403


def test_duplicating_keeps_only_what_you_hold(lead_client, db, tenant):
    admin_id = roles.builtin(db, "admin").id
    body = lead_client.post(f"/api/roles/{admin_id}/duplicate", params=q(tenant), headers=H).json()
    assert body["name"] == "Admin (copy)" and set(body["caps"]) == {c.value for c in LEAD_CAPS}


@pytest.mark.parametrize("key", ["owner", "admin", "manager", "staff"])
def test_assigning_a_role_above_your_own(lead_client, db, tenant, invites_on, key):
    role_id = roles.builtin(db, key).id
    resp = lead_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                            json={"email": "new@example.com", "full_name": "Ana Kaya", "role_id": role_id})
    assert resp.status_code == 403


def test_changing_someone_to_a_role_above_your_own(lead_client, db, tenant, receptionist):
    viewers = custom_role(db, tenant, "Viewers", Cap.CALLS_VIEW)
    target = f"/api/tenants/{tenant.id}/members/{receptionist.id}"
    # Receptionist holds calls the lead doesn't: they can't change her at all.
    assert lead_client.put(target, headers=H, json={"role_id": viewers.id}).status_code == 403
    person = make_member(db, tenant, "viewer2@test.com", viewers)
    target = f"/api/tenants/{tenant.id}/members/{person.id}"
    assert lead_client.put(target, headers=H, json={"role": "manager"}).status_code == 403
    assert lead_client.put(target, headers=H, json={"role_id": roles.builtin(db, "admin").id}).status_code == 403


def test_the_lead_can_give_what_they_hold(lead_client, db, tenant, invites_on):
    viewers = custom_role(db, tenant, "Viewers", Cap.CALLS_VIEW)
    resp = lead_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                            json={"email": "new@example.com", "full_name": "Ana Kaya", "role_id": viewers.id})
    assert resp.status_code == 201
    body = resp.json()
    assert (body["role"], body["role_id"], body["role_name"]) == ("custom", viewers.id, "Viewers")
    assert body["can_export"] is True and body["capabilities"] == ["calls.view"]


def test_another_organisations_role_is_not_found(owner_client, db, tenant, bluebay, staff):
    theirs = custom_role(db, bluebay, "Bluebay desk", Cap.CALLS_VIEW)
    for method, path in (("PATCH", f"/api/roles/{theirs.id}"), ("DELETE", f"/api/roles/{theirs.id}"),
                         ("POST", f"/api/roles/{theirs.id}/duplicate")):
        resp = owner_client.request(method, path, params=q(tenant), headers=H, json={} if method == "PATCH" else None)
        assert resp.status_code == 404, (method, path)
    resp = owner_client.put(f"/api/tenants/{tenant.id}/members/{staff.id}", headers=H, json={"role_id": theirs.id})
    assert resp.status_code == 404


def test_naming_another_organisation_hides_its_roles(owner_client, bluebay):
    assert owner_client.get("/api/roles", params=q(bluebay)).status_code == 404


def test_the_last_owner_cant_be_demoted_by_role_id(super_admin_client, db, tenant, owner):
    staff_id = roles.builtin(db, "staff").id
    resp = super_admin_client.put(f"/api/tenants/{tenant.id}/members/{owner.id}", headers=H,
                                  json={"role_id": staff_id})
    assert resp.status_code == 409
    assert membership(db, owner, tenant).role_ref.key == "owner"


def test_admins_cant_make_owners_by_role_id(admin_client, db, tenant, staff):
    owner_id = roles.builtin(db, "owner").id
    resp = admin_client.put(f"/api/tenants/{tenant.id}/members/{staff.id}", headers=H, json={"role_id": owner_id})
    assert resp.status_code == 403


def test_a_role_change_is_audited_with_before_and_after(owner_client, db, tenant, staff):
    receptionist_id = roles.builtin(db, "receptionist").id
    resp = owner_client.put(f"/api/tenants/{tenant.id}/members/{staff.id}", headers=H,
                            json={"role_id": receptionist_id})
    assert resp.status_code == 200 and resp.json()["role"] == "receptionist"
    event = last_audit(db, "user.role_changed")
    assert (event.details["from"], event.details["to"]) == ("Staff", "Receptionist")
    assert "calls.take" in event.details["caps"]["after"] and "calls.take" not in event.details["caps"]["before"]


def test_a_custom_role_is_recorded_by_name_in_the_audit_log(lead_client, db, tenant):
    lead_client.post("/api/roles", params=q(tenant), headers=H, json={"name": "Viewers", "caps": ["calls.view"]})
    assert last_audit(db, "role.created").actor_role == "Team lead"


# ------------------------------------------------------------------ the Receptionist


def test_the_receptionist_cant_open_settings_people_knowledge_or_usage(receptionist_client, tenant):
    for path in (f"/api/tenants/{tenant.id}", f"/api/tenants/{tenant.id}/members", "/api/knowledge", "/api/usage"):
        assert receptionist_client.get(path, params=q(tenant)).status_code == 403, path
    assert receptionist_client.get("/api/call-logs", params=q(tenant)).status_code == 200


def test_receptionist_on_invite(owner_client, tenant, invites_on):
    resp = owner_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                             json={"email": "desk@example.com", "full_name": "Desk Person", "role": "receptionist"})
    assert resp.status_code == 201 and resp.json()["role_name"] == "Receptionist"
    assert "calls.take" in resp.json()["capabilities"] and "calls.export" not in resp.json()["capabilities"]


# ------------------------------------------------------------------ each person's extension


def test_set_an_extension_on_the_persons_page(owner_client, db, tenant, receptionist):
    target = f"/api/tenants/{tenant.id}/members/{receptionist.id}"
    assert owner_client.put(target, headers=H, json={"extension": "20#4"}).status_code == 422
    assert owner_client.put(target, headers=H, json={"extension": "204"}).json()["extension"] == "204"
    assert last_audit(db, "user.extension_changed").details["to"] == "204"
    assert owner_client.put(target, headers=H, json={"extension": None}).json()["extension"] is None


def test_my_own_extension(receptionist_client, db, tenant, bluebay):
    resp = receptionist_client.put(f"/auth/organisations/{tenant.id}/extension", headers=H, json={"extension": "204"})
    assert resp.status_code == 200 and resp.json()["active"]["extension"] == "204"
    assert resp.json()["memberships"][0]["extension"] == "204"
    assert receptionist_client.put(f"/auth/organisations/{tenant.id}/extension", headers=H,
                                   json={"extension": "abc"}).status_code == 422
    assert receptionist_client.put(f"/auth/organisations/{bluebay.id}/extension", headers=H,
                                   json={"extension": "204"}).status_code == 404


# ------------------------------------------------------------------ Take call


@pytest.fixture
def live_call(db, tenant):
    tenant.allow_live_transfer = True
    tenant.ai_fallback_extension = "100"
    db.commit()
    registry.clear()
    registry.upsert(LIVE, tenant.id, caller_id="+971501234567", status="in_progress")
    yield
    registry.clear()


@pytest.fixture
def telephony(monkeypatch):
    calls = []
    answer = {"result": "put_through"}

    async def put_through(call_uuid, extension, *, by, reason, ring_seconds):
        calls.append((call_uuid, extension, by, reason))
        return answer["result"]

    monkeypatch.setattr(telephony_control, "put_through", put_through)
    return calls, answer


def _with_extension(db, user, tenant, extension="204"):
    m = membership(db, user, tenant)
    m.extension = extension
    db.commit()


def test_take_a_call_to_your_own_extension(receptionist_client, db, tenant, receptionist, live_call, telephony):
    _with_extension(db, receptionist, tenant)
    resp = receptionist_client.post(f"/api/live-calls/{LIVE}/take", headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "put_through", "extension": "204"}
    calls, _ = telephony
    assert calls == [(LIVE, "204", "Reception (Receptionist)", "taken")]
    event = last_audit(db, "live_call.taken")
    assert (event.outcome, event.actor_role, event.details["extension"]) == ("success", "receptionist", "204")


def test_no_extension_asks_for_one(receptionist_client, live_call, telephony):
    resp = receptionist_client.post(f"/api/live-calls/{LIVE}/take", headers=H)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "no_extension"
    assert telephony[0] == []


def test_take_is_refused_when_live_transfer_is_off(receptionist_client, db, tenant, receptionist, live_call,
                                                   telephony):
    _with_extension(db, receptionist, tenant)
    tenant.allow_live_transfer = False
    db.commit()
    resp = receptionist_client.post(f"/api/live-calls/{LIVE}/take", headers=H)
    assert resp.status_code == 409 and "off for this organisation" in resp.json()["detail"]
    assert telephony[0] == []


def test_one_taker_per_call(receptionist_client, db, tenant, receptionist, live_call, telephony):
    _with_extension(db, receptionist, tenant)
    registry.claim(LIVE, "Alex Kim")
    resp = receptionist_client.post(f"/api/live-calls/{LIVE}/take", headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == "Already taken by Alex Kim."


def test_nobody_answered_lets_someone_try_again(receptionist_client, db, tenant, receptionist, live_call, telephony):
    _with_extension(db, receptionist, tenant)
    telephony[1]["result"] = "no_answer"
    resp = receptionist_client.post(f"/api/live-calls/{LIVE}/take", headers=H)
    assert resp.status_code == 200 and resp.json()["result"] == "no_answer"
    assert "taken_by" not in registry.active(None)[0]


def test_staff_cant_take_calls(staff_client, live_call, telephony):
    assert staff_client.post(f"/api/live-calls/{LIVE}/take", headers=H).status_code == 403


def test_another_organisations_call_is_not_found(app, db, bluebay, live_call, telephony):
    theirs = make_member(db, bluebay, "desk@bluebay.test", "receptionist")
    _with_extension(db, theirs, bluebay)
    client = authenticate(TestClient(app), theirs)
    assert client.post(f"/api/live-calls/{LIVE}/take", headers=H).status_code == 404


def test_the_options_say_what_this_person_may_do(app, db, tenant, receptionist, staff_client, receptionist_client,
                                                  live_call):
    _with_extension(db, receptionist, tenant)
    assert receptionist_client.get("/api/live-calls/options").json() == {
        "allow_live_transfer": True, "can_send_to_fallback": True, "fallback_extension": "100", "can_take": True,
        "extension": "204", "can_meet": False, "can_meet_outside": False, "meetings_enabled": False,
        "meeting_max_people": 6,
        "destinations": [{"name": "billing", "extension": "1001", "kind": "department"},
                         {"name": "support", "extension": "1002", "kind": "department"}]}
    assert staff_client.get("/api/live-calls/options").json() == {
        "allow_live_transfer": True, "can_send_to_fallback": False, "fallback_extension": None, "can_take": False,
        "extension": None, "can_meet": False, "can_meet_outside": False, "meetings_enabled": False,
        "meeting_max_people": 6, "destinations": []}
    tenant.allow_live_transfer = False
    db.commit()
    off = receptionist_client.get("/api/live-calls/options").json()
    assert not off["can_take"] and not off["can_send_to_fallback"]


def test_a_member_of_two_organisations_has_an_extension_in_each(app, db, tenant, bluebay, receptionist):
    add_membership(db, receptionist, bluebay, "receptionist", extension="301")
    _with_extension(db, receptionist, tenant, "204")
    client = authenticate(TestClient(app), receptionist)
    me = client.get("/auth/me", params=q(bluebay)).json()
    assert me["active"]["extension"] == "301"
    assert {m["tenant_id"]: m["extension"] for m in me["memberships"]} == {tenant.id: "204", bluebay.id: "301"}
