"""Who on the staff directory a call can be emailed to: the organisation's own setting, staff_share_mode.

"domains" (the default, and every organisation's until someone changes it) is v1.23.0's rule: an address at a domain
an Owner or Admin signs in with, never a public provider. "anyone" offers everyone on the staff directory with a
plain (ASCII) address, whatever its domain, Gmail included. "off" offers nobody. Only someone holding
settings.sharing (Owners and Admins, or anyone given it) changes it, and each change is audited.

Whatever the setting, the rest stays as it was: the address comes from the server's staff list, never the request; a
changed address is a 409; no transcript, no "View in Keevah" link; encrypted email only; ten people; the rate limit;
and the call_logs.shared audit line.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.models import AuditEvent, MemberRole, Role, Speaker, Tenant, Transcript
from backend.permissions import (
    BUILTIN_ROLES,
    CAP_INFO,
    PERSON_GRANTABLE,
    ROLE_CAPS,
    TENANT_FIELD_CAPS,
    Access,
    Cap,
    RoleSpec,
    effective_caps,
)
from backend.services.email_service import NO_SERVER, NO_TLS
from tests.conftest import authenticate, make_call_log, make_member, make_tenant
from tests.test_email_service import H, _no_server_from_env, save_server  # noqa: F401 (fixtures)
from tests.test_share_call_staff import LINK_BASE, links, listed, mail, offered, share, staff_list  # noqa: F401

OFF = "Emailing calls to the staff directory is turned off for this organisation."
REASONS = ("no_email", "domain", "public", "member", "not_ascii", "off")


def set_mode(db, tenant, mode: str) -> None:
    tenant.staff_share_mode = mode
    db.commit()


def nothing_hidden(**counts) -> dict:
    return {**dict.fromkeys(REASONS, 0), **counts}


def url(tenant, rest=""):
    return f"/api/tenants/{tenant.id}{rest}"


def client_for(app, db, tenant, email, role="receptionist", **access):
    return authenticate(TestClient(app), make_member(db, tenant, email, role, **access))


def changes(db, action="tenant.staff_share_mode_changed") -> list[dict]:
    db.expire_all()
    return [e.details for e in db.scalars(select(AuditEvent).where(AuditEvent.action == action)
                                          .order_by(AuditEvent.id))]


# ---------------------------------------------------------------- the capability

def test_the_capability_is_explained_grantable_and_changes_the_field():
    assert Cap.SETTINGS_SHARING == "settings.sharing"
    info = CAP_INFO[Cap.SETTINGS_SHARING]
    assert (info.group, info.label) == ("Reception", "Manage who calls can be emailed to")
    assert info.explanation == ("Choose whether calls can be emailed to people on the staff directory, and to which "
                                "of them.")
    assert Cap.SETTINGS_SHARING in PERSON_GRANTABLE
    assert TENANT_FIELD_CAPS["staff_share_mode"] == Cap.SETTINGS_SHARING  # one capability, not the staff list's


def test_owners_and_admins_hold_it_and_nobody_else_by_default():
    for key in ("owner", "admin"):
        assert Cap.SETTINGS_SHARING in ROLE_CAPS[key]
    for key in ("manager", "receptionist", "staff"):
        assert Cap.SETTINGS_SHARING not in ROLE_CAPS[key]
    # Editing the staff list or departments never brings it.
    manager = RoleSpec(None, "manager", "Manager", BUILTIN_ROLES["manager"].caps)
    assert Cap.SETTINGS_SHARING not in effective_caps(manager, Access(True, True, None))
    clerk = RoleSpec(None, "receptionist", "Receptionist", BUILTIN_ROLES["receptionist"].caps)
    assert Cap.SETTINGS_SHARING not in effective_caps(
        clerk, Access(True, False, None, frozenset({Cap.SETTINGS_STAFF})))


def test_a_department_limit_does_not_narrow_it():
    clerk = RoleSpec(None, "receptionist", "Receptionist", BUILTIN_ROLES["receptionist"].caps)
    given = effective_caps(clerk, Access(True, False, frozenset({"support"}), frozenset({Cap.SETTINGS_SHARING})))
    assert Cap.SETTINGS_SHARING in given
    desk = RoleSpec(99, None, "Front desk", frozenset({Cap.CALLS_VIEW, Cap.SETTINGS_SHARING}))
    assert Cap.SETTINGS_SHARING in effective_caps(desk, Access(True, True, frozenset({"support"})))


# ---------------------------------------------------------------- the default, and older databases

def test_an_organisation_starts_on_domains(db, tenant, admin_client):
    assert tenant.staff_share_mode == "domains"
    assert admin_client.get(url(tenant)).json()["staff_share_mode"] == "domains"


def test_a_database_from_before_the_setting_gets_domains(tmp_path):
    from backend.database import Base, get_engine, run_migrations

    engine = get_engine(f"sqlite:///{tmp_path / 'old.db'}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            make_tenant(db, "Old", "old")
        with engine.begin() as conn:  # v1.23.0's shape
            conn.execute(text("ALTER TABLE tenants DROP COLUMN staff_share_mode"))
        run_migrations(engine)
        run_migrations(engine)  # twice: nothing to do the second time
        with engine.connect() as conn:
            assert conn.execute(text("SELECT staff_share_mode FROM tenants")).scalar_one() == "domains"
    finally:
        engine.dispose()


# ---------------------------------------------------------------- who is offered, by mode

def test_domains_is_v1_23_0s_rule_and_says_why_people_were_left_out(db, tenant, admin_client):
    staff_list(db, tenant,
               ("Bob Lee", "bob@test.com"),
               ("Gee Mail", "gee@gmail.com"),
               ("Far Away", "far@unrelated.example"),
               ("No Mail", None),
               ("Pat Kay", "pat@straße.example"),
               ("Admin Twin", "admin@test.com"))
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == {
        "people": [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}],
        "hidden_public": 1, "mode": "domains",
        "hidden": nothing_hidden(no_email=1, domain=1, public=1, member=1, not_ascii=1), "transcripts": False}


def test_anyone_offers_staff_at_public_providers_and_unrelated_domains(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    staff_list(db, tenant,
               ("Bob Lee", "bob@test.com"),
               ("Gee Mail", "gee@GMAIL.com"),
               ("Far Away", "far@unrelated.example"),
               ("Duck Duck", "dd@duck.com"))
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == {"people": [
        {"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"},
        {"key": "duck duck", "name": "Duck Duck", "email": "dd@duck.com"},
        {"key": "far away", "name": "Far Away", "email": "far@unrelated.example"},
        {"key": "gee mail", "name": "Gee Mail", "email": "gee@gmail.com"},
    ], "hidden_public": 0, "mode": "anyone", "hidden": nothing_hidden(), "transcripts": False}
    response = share(admin_client, call, staff=[("gee mail", "gee@gmail.com"), ("far away", "far@unrelated.example")])
    assert response.status_code == 200, response.text
    assert response.json() == {"sent": ["gee@gmail.com", "far@unrelated.example"], "failed": []}
    assert [m["to"] for m in mail] == ["gee@gmail.com", "far@unrelated.example"]


def test_anyone_still_refuses_no_email_non_ascii_and_members(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    make_member(db, tenant, "mia@gmail.com", MemberRole.staff)
    staff_list(db, tenant,
               ("No Mail", None),
               ("Blank Mail", ""),
               ("Two Mails", "evil@evil.example, two@test.com"),  # not one plain address: never offered
               ("Cr Lf", "crlf@test.com\r\nBcc: evil@evil.example"),
               ("Pat Kay", "pat@straße.example"),
               ("Pat Puny", "pat@xn--strae-oqa.example"),
               ("Mia Twin", "MIA@gmail.com"),  # a member: picked as a member instead
               ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    body = listed(admin_client, call)
    assert body["people"] == [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}]
    assert body["hidden"] == nothing_hidden(no_email=4, not_ascii=2, member=1)
    for key, shown, said in (("no mail", "x@test.com", "No Mail has no email address in the staff list."),
                             ("pat kay", "pat@strasse.example", "Pat Kay's email address has accented"),
                             ("mia twin", "mia@gmail.com", "Mia Twin is a member now")):
        response = share(admin_client, call, staff=[(key, shown)])
        assert response.status_code == 422, key
        assert response.json()["detail"].startswith(said)
    assert mail == []


def test_off_offers_nobody_and_refuses_a_staff_pick(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "off")
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"), ("Gee Mail", "gee@gmail.com"), ("No Mail", None))
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == {"people": [], "hidden_public": 0, "mode": "off",
                                          "hidden": nothing_hidden(off=3), "transcripts": False}
    for picks in ([("bob lee", "bob@test.com")], [("nobody", "x@test.com")]):
        response = share(admin_client, call, user_ids=[admin.id], staff=picks)
        assert response.status_code == 422
        assert response.json()["detail"] == OFF
    assert mail == []
    # Members still get it.
    response = share(admin_client, call, user_ids=[admin.id])
    assert response.status_code == 200 and response.json()["sent"] == ["admin@test.com"]


@pytest.mark.parametrize("mode", ["off", "domains", "anyone"])
def test_the_hidden_counts_add_up(db, tenant, admin_client, mode):
    make_member(db, tenant, "boss@gmail.com", MemberRole.owner)
    set_mode(db, tenant, mode)
    staff_list(db, tenant,
               ("Bob Lee", "bob@test.com"), ("Gee Mail", "gee@gmail.com"), ("Far Away", "far@unrelated.example"),
               ("No Mail", None), ("Pat Kay", "pat@straße.example"), ("Boss Twin", "boss@gmail.com"),
               ("Admin Twin", "admin@test.com"), ("Cy Ray", "cy@test.com"))
    tenant.staff_directory = [*tenant.staff_directory, {"name": "bob  LEE", "extension": "299", "email": "b2@test.com"}]
    db.commit()  # the same key twice (an old list): counted once, as the staff list reads it
    body = listed(admin_client, make_call_log(db, tenant))
    assert set(body["hidden"]) == set(REASONS)
    assert len(body["people"]) + sum(body["hidden"].values()) == 8
    assert body["hidden_public"] == body["hidden"]["public"]
    assert body["mode"] == mode


def test_the_gate_reads_the_mode(db, tenant, admin):  # admin@test.com: test.com is the organisation's domain
    from backend.routers.call_logs import _members, _StaffGate

    gmail, far = {"name": "Gee", "email": "gee@gmail.com"}, {"name": "Far", "email": "far@unrelated.example"}
    ours, none = {"name": "Bob", "email": "bob@test.com"}, {"name": "No", "email": None}
    members = _members(db, tenant.id)
    expected = {"off": ["off", "off", "off", "off"], "domains": ["public", "domain", None, "no_email"],
                "anyone": [None, None, None, "no_email"]}
    for mode, reasons in expected.items():
        gate = _StaffGate(db, members, mode)
        assert gate.mode == mode
        assert [gate.reason(p) for p in (gmail, far, ours, none)] == reasons, mode
    # Anything else stored there (a hand-edited database) offers nobody.
    for odd in ("everyone", "", None, "ANYONE"):
        assert _StaffGate(db, members, odd).reason(ours) == "off"
    # And the mode is never assumed: every caller says which.
    with pytest.raises(TypeError):
        _StaffGate(db, members)  # type: ignore[call-arg]


def test_an_unknown_stored_value_reads_as_off_everywhere_and_blocks_no_save(
        db, tenant, admin_client, manager_client, mail):
    """A value the API never writes (a hand-edited database): the organisation reads "off", which is what the gate
    does with it, so the form shows what happens and a save sending it back as shown isn't a change."""
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    set_mode(db, tenant, "everyone")
    assert admin_client.get(url(tenant)).json()["staff_share_mode"] == "off"
    assert manager_client.get(url(tenant)).json()["staff_share_mode"] == "off"
    assert listed(admin_client, make_call_log(db, tenant))["mode"] == "off"
    # A full-view admin saving the whole form as it came back, with one real change.
    response = admin_client.put(url(tenant), json={"ring_seconds": 41, "staff_share_mode": "off"}, headers=H)
    assert response.status_code == 200, response.text
    assert response.json()["staff_share_mode"] == "off" and response.json()["ring_seconds"] == 41
    # Someone who can't change it, sending it back as shown, isn't refused either.
    response = manager_client.put(url(tenant), json={"staff_share_mode": "off", "opening_hours": None}, headers=H)
    assert response.status_code == 200, response.text
    assert changes(db) == []  # nothing was changed, so nothing is recorded
    assert admin_client.put(url(tenant), json={"staff_share_mode": None}, headers=H).status_code == 422  # never null
    # Choosing one for real replaces it, and says what was there.
    assert admin_client.put(url(tenant), json={"staff_share_mode": "anyone"}, headers=H).status_code == 200
    assert changes(db) == [{"field": "staff_share_mode", "from": "everyone", "to": "anyone"}]


# ---------------------------------------------------------------- the safety rules hold in "anyone"

def test_anyone_still_sends_to_the_staff_lists_address_without_a_link_or_transcript(
        db, tenant, super_admin, admin, admin_client, mail, links):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    staff_list(db, tenant, ("Gee Mail", "gee@gmail.com"))
    call = make_call_log(db, tenant)
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="My card number is 4111"))
    db.commit()
    gee = ("gee mail", "gee@gmail.com")
    # No address is ever taken from the request.
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={
        "staff": [{"key": "gee mail", "email": "gee@gmail.com", "to": "leak@evil.example"}]})
    assert response.status_code == 422
    for shown in ("leak@evil.example", "GEE@gmail.com"):
        response = share(admin_client, call, staff=[("gee mail", shown)])
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "staff_email_changed"
    # The list changes after the dialog showed it.
    staff_list(db, tenant, ("Gee Mail", "gee.new@gmail.com"))
    assert share(admin_client, call, staff=[gee]).status_code == 409
    staff_list(db, tenant, ("Gee Mail", "gee@gmail.com"))
    # No transcript, whatever the organisation's own setting.
    tenant.email_include_transcript = True
    db.commit()
    response = share(admin_client, call, staff=[gee], transcript=True)
    assert response.status_code == 422 and "can't be sent a transcript" in response.json()["detail"]
    assert mail == []

    response = share(admin_client, call, user_ids=[admin.id], staff=[gee])
    assert response.status_code == 200 and response.json()["sent"] == ["admin@test.com", "gee@gmail.com"]
    member, person = mail
    assert f"{LINK_BASE}/call-logs/{call.id}" in member["text"]
    for body in (person["text"], person["html"]):
        assert "4111" not in body and "View in Keevah" not in body and LINK_BASE not in body
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.shared").all()
    assert event.details == {"to": ["admin@test.com", "gee@gmail.com"], "parts": ["details", "summary"],
                             "staff": ["gee@gmail.com"]}


def test_anyone_still_needs_an_encrypted_server(db, tenant, super_admin, admin_client, mail):
    set_mode(db, tenant, "anyone")
    staff_list(db, tenant, ("Gee Mail", "gee@gmail.com"))
    call = make_call_log(db, tenant)
    response = share(admin_client, call, staff=[("gee mail", "gee@gmail.com")])
    assert response.status_code == 409 and NO_SERVER in response.json()["detail"]
    save_server(db, super_admin, smtp_use_tls=False)
    response = share(admin_client, call, staff=[("gee mail", "gee@gmail.com")])
    assert response.status_code == 409 and response.json()["detail"] == NO_TLS
    assert mail == []
    assert db.query(AuditEvent).filter_by(action="call_logs.shared").count() == 0


def test_anyone_still_takes_ten_people_at_most(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    staff_list(db, tenant, *[(f"Person {chr(65 + i)}", f"p{i}@gmail.com") for i in range(11)])
    call = make_call_log(db, tenant)
    picks = [(p["key"], p["email"]) for p in offered(admin_client, call)]
    assert len(picks) == 11
    assert share(admin_client, call, staff=picks).status_code == 422
    assert mail == []
    assert share(admin_client, call, staff=picks[:10]).status_code == 200
    assert len(mail) == 10


def test_anyone_is_still_rate_limited(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    staff_list(db, tenant, ("Gee Mail", "gee@gmail.com"))
    call = make_call_log(db, tenant)
    codes = [share(admin_client, call, staff=[("gee mail", "gee@gmail.com")]).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    assert len(mail) == 10


def test_anyone_never_reaches_a_forged_key_or_another_organisations_staff(
        db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    set_mode(db, tenant, "anyone")
    other = make_tenant(db, "Other", "other")
    set_mode(db, other, "anyone")
    make_member(db, other, "them@other.example", MemberRole.admin)
    staff_list(db, other, ("Eve Ray", "eve@gmail.com"), ("Bob Lee", "bob@gmail.com"))
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    ours, foreign = make_call_log(db, tenant), make_call_log(db, other)
    assert offered(admin_client, ours) == [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}]
    assert admin_client.get(f"/api/call-logs/{foreign.id}/staff-recipients").status_code == 404
    assert share(admin_client, foreign, staff=[("eve ray", "eve@gmail.com")]).status_code == 404
    for key in ("eve ray", "nobody", "eve@gmail.com"):
        response = share(admin_client, ours, staff=[(key, "eve@gmail.com")])
        assert response.status_code == 422
        assert response.json()["detail"] == "Someone you picked isn't in this organisation's staff list."
    assert share(admin_client, ours, staff=[("bob lee", "bob@gmail.com")]).status_code == 409  # the other Bob's
    assert mail == []


def test_each_organisation_has_its_own_setting(db, tenant, super_admin, super_admin_client):
    other = make_tenant(db, "Other", "other")
    make_member(db, other, "them@other.example", MemberRole.admin)
    set_mode(db, other, "anyone")
    for org in (tenant, other):
        staff_list(db, org, ("Gee Mail", "gee@gmail.com"))
    assert offered(super_admin_client, make_call_log(db, tenant)) == []
    assert [p["email"] for p in offered(super_admin_client, make_call_log(db, other))] == ["gee@gmail.com"]


# ---------------------------------------------------------------- changing it

def test_an_admin_changes_it_and_each_change_is_audited(db, tenant, admin_client, monkeypatch):
    synced = []
    monkeypatch.setattr("backend.routers.tenants.asterisk_config.sync", lambda *_a, **_k: synced.append(1))
    for mode in ("anyone", "off", "domains"):
        response = admin_client.put(url(tenant), json={"staff_share_mode": mode}, headers=H)
        assert response.status_code == 200, response.text
        assert response.json()["staff_share_mode"] == mode
    db.expire_all()
    assert db.get(Tenant, tenant.id).staff_share_mode == "domains"
    assert changes(db) == [{"field": "staff_share_mode", "from": "domains", "to": "anyone"},
                           {"field": "staff_share_mode", "from": "anyone", "to": "off"},
                           {"field": "staff_share_mode", "from": "off", "to": "domains"}]
    events = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.staff_share_mode_changed")).all()
    assert {(e.tenant_id, e.target_type, e.target_id) for e in events} == {(tenant.id, "tenant", str(tenant.id))}
    assert changes(db, "tenant.updated") == []  # its own line, not a general one
    # The same value again changes nothing and records nothing.
    assert admin_client.put(url(tenant), json={"staff_share_mode": "domains"}, headers=H).status_code == 200
    assert len(changes(db)) == 3
    assert synced == []  # nothing to rewrite on the phone system


@pytest.mark.parametrize("value", ["everyone", "", "ANYONE", None, 1, True, ["anyone"]])
def test_only_the_three_values_are_taken(db, tenant, admin_client, value):
    response = admin_client.put(url(tenant), json={"staff_share_mode": value}, headers=H)
    assert response.status_code == 422, value
    db.expire_all()
    assert db.get(Tenant, tenant.id).staff_share_mode == "domains"
    assert changes(db) == []


def test_someone_who_only_edits_the_staff_list_cannot_change_it(app, db, tenant):
    clerk = client_for(app, db, tenant, "clerk@test.com", extra_caps=["settings.staff"])
    response = clerk.put(url(tenant), json={"staff_share_mode": "anyone"}, headers=H)
    assert response.status_code == 403
    # ...but still edits the list, and may send the setting back as it is.
    person = {"name": "Bob Lee", "extension": "1023", "department": None, "email": "bob@gmail.com"}
    response = clerk.put(url(tenant), json={"staff_directory": [person], "staff_share_mode": "domains"}, headers=H)
    assert response.status_code == 200, response.text
    assert clerk.get(url(tenant)).json()["staff_share_mode"] == "domains"  # they see it on the Staff page
    db.expire_all()
    assert db.get(Tenant, tenant.id).staff_share_mode == "domains"
    assert changes(db) == []


@pytest.mark.parametrize(("who", "expected"), [
    ("owner", 200), ("admin", 200), ("super_admin", 200),
    ("manager", 403), ("manager_limited", 403), ("receptionist", 403), ("staff", 403),
    ("receptionist_with_staff_list", 403), ("staff_with_sharing", 200), ("limited_staff_with_sharing", 200),
    ("outsider", 404),
])
def test_who_may_change_it(app, db, tenant, super_admin, bluebay, who, expected):
    people = {
        "owner": ("o@test.com", "owner", {}), "admin": ("a@test.com", "admin", {}),
        "manager": ("m@test.com", "manager", {}), "manager_limited": ("ml@test.com", "manager", {"departments": ["support"]}),
        "receptionist": ("r@test.com", "receptionist", {}), "staff": ("s@test.com", "staff", {}),
        "receptionist_with_staff_list": ("rs@test.com", "receptionist", {"extra_caps": ["settings.staff"]}),
        "staff_with_sharing": ("sh@test.com", "staff", {"extra_caps": ["settings.sharing"]}),
        "limited_staff_with_sharing": ("lsh@test.com", "staff",
                                       {"extra_caps": ["settings.sharing"], "departments": ["support"]}),
    }
    if who == "super_admin":
        client = authenticate(TestClient(app), super_admin)
    elif who == "outsider":
        client = authenticate(TestClient(app), make_member(db, bluebay, "x@bluebay.test", MemberRole.admin))
    else:
        email, role, access = people[who]
        client = client_for(app, db, tenant, email, role, **access)
    response = client.put(url(tenant), json={"staff_share_mode": "anyone"}, headers=H)
    assert response.status_code == expected, response.text
    db.expire_all()
    assert db.get(Tenant, tenant.id).staff_share_mode == ("anyone" if expected == 200 else "domains")


def test_extra_access_gives_it_to_one_person(app, db, tenant, owner_client, staff):
    person = authenticate(TestClient(app), staff)
    assert person.get(url(tenant)).status_code == 403
    assert person.put(url(tenant), json={"staff_share_mode": "anyone"}, headers=H).status_code == 403
    granted = owner_client.put(f"/api/tenants/{tenant.id}/members/{staff.id}", headers=H,
                               json={"extra_caps": ["settings.sharing"]})
    assert granted.status_code == 200, granted.text
    assert granted.json()["extra_caps"] == ["settings.sharing"]
    assert "settings.sharing" in person.get("/auth/me").json()["active"]["capabilities"]
    tenant.staff_directory = [{"name": "Bob Lee", "extension": "1023", "department": None, "email": "bob@test.com"}]
    tenant.pbx_host = "pbx.secret.example"
    db.commit()
    # They see the setting and nothing else of the organisation: not even the staff list.
    seen = person.get(url(tenant)).json()
    assert seen["staff_share_mode"] == "domains"
    assert seen["staff_directory"] == [] and seen["department_extensions"] == {} and seen["pbx_host"] == ""
    response = person.put(url(tenant), json={"staff_share_mode": "anyone"}, headers=H)
    assert response.status_code == 200, response.text
    assert response.json()["staff_share_mode"] == "anyone" and response.json()["staff_directory"] == []
    assert person.put(url(tenant), json={"staff_directory": []}, headers=H).status_code == 403
    assert person.put(url(tenant), json={"ring_seconds": 40}, headers=H).status_code == 403
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.staff_share_mode_changed")).all()
    assert event.actor_id == staff.id and event.details == {"field": "staff_share_mode", "from": "domains",
                                                            "to": "anyone"}


def test_the_role_editor_can_tick_it(app, db, tenant):
    owner = client_for(app, db, tenant, "o2@test.com", "owner")
    made = owner.post("/api/roles", params={"tenant_id": tenant.id}, headers=H,
                      json={"name": "Front desk", "caps": ["settings.sharing"]})
    assert made.status_code == 201, made.text
    assert made.json()["caps"] == ["settings.sharing"]  # it brings nothing else with it
    (reception,) = [g for g in owner.get("/api/permissions").json() if g["label"] == "Reception"]
    keys = [p["key"] for p in reception["permissions"]]
    assert keys[keys.index("settings.staff") + 1] == "settings.sharing"  # listed after the staff list
    role = db.get(Role, made.json()["id"])
    desk = client_for(app, db, tenant, "desk@test.com", role)
    assert desk.put(url(tenant), json={"staff_share_mode": "off"}, headers=H).status_code == 200


def test_the_staff_page_shows_it_to_everyone_who_can_open_the_page(app, db, tenant, manager_client):
    set_mode(db, tenant, "anyone")
    assert manager_client.get(url(tenant)).json()["staff_share_mode"] == "anyone"
    clerk = client_for(app, db, tenant, "clerk@test.com", extra_caps=["settings.staff"])
    assert clerk.get(url(tenant)).json()["staff_share_mode"] == "anyone"
