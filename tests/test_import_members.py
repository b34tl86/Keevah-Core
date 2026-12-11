"""Uploading members from a CSV or Excel file: preview, apply, template and current list. Every row goes through the
same rules as inviting someone or changing their access by hand."""
import csv
import io

import pytest
from sqlalchemy import func, select

from backend.models import AuditEvent, MemberRole, Membership, Role, User
from backend.permissions import BUILTIN_ROLES, Cap
from backend.routers import invites
from backend.services import roles
from backend.services.memberships import CANNOT_GRANT, LAST_OWNER
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
COLUMNS = ["Name", "Email", "Role", "Extension", "Departments"]
HEADER = ",".join(COLUMNS) + "\n"

SELF = "Change your own access from another Owner or Admin."
NO_CHANGE_RIGHT = "You can't change existing members' access."
NAME_BY_PERSON = "Name changes are made by the person."


def url(tenant, rest):
    return f"/api/tenants/{tenant.id}/imports/members/{rest}"


def post(client, tenant, rest, lines, name="members.csv", **data):
    body = (HEADER + "\n".join(lines) + "\n").encode("utf-8")
    return client.post(url(tenant, rest), headers=H, files={"file": (name, body, "text/csv")}, data=data)


def preview(client, tenant, *lines):
    resp = post(client, tenant, "preview", lines)
    assert resp.status_code == 200, resp.text
    return resp.json()


def apply(client, tenant, *lines, mode="add_update"):
    resp = post(client, tenant, "apply", lines, mode=mode)
    assert resp.status_code == 200, resp.text
    return resp.json()


def statuses(result):
    return [(r["status"], r["reason"]) for r in result["rows"]]


def membership_of(db, tenant, email) -> Membership | None:
    db.expire_all()
    return db.scalar(select(Membership).join(User, User.id == Membership.user_id)
                     .where(Membership.tenant_id == tenant.id, func.lower(User.email) == email))


def count(db, tenant) -> int:
    return db.scalar(select(func.count(Membership.id)).where(Membership.tenant_id == tenant.id))


@pytest.fixture
def inviter_client(app, db, tenant):
    """Someone whose role lets them invite but not change existing members' access."""
    caps = BUILTIN_ROLES["manager"].caps | {Cap.MEMBERS_VIEW, Cap.MEMBERS_INVITE}
    role = Role(tenant_id=tenant.id, name="Office lead", description="", is_builtin=False,
                caps=sorted(c.value for c in caps))
    db.add(role)
    db.commit()
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), make_member(db, tenant, "lead.office@test.com", role))


def test_preview_marks_each_row_and_stores_nothing(owner_client, db, tenant, owner, staff, switched_off,
                                                    invites_on):
    before = count(db, tenant)
    result = preview(owner_client, tenant,
                     "Ola Berg,ola@example.com,staff,301,billing; Support",   # new (role and departments any case)
                     "Staff,STAFF@test.com,Receptionist,,",                   # update: role differs
                     "Off,off@test.com,Staff,,",                              # no change (switched off too)
                     "Someone Else,staff@test.com,Staff,,",                   # ... twice, in fact
                     "Pat,not-an-email,Staff,,",
                     "Pat,pat@example.com,Boss,,",
                     "Pat,pat2@example.com,Staff,,Nowhere",
                     "Pat,pat3@example.com,Staff,12ab,",
                     "Owner,owner@test.com,Admin,,")                          # a change to your own row
    assert statuses(result) == [
        ("new", None),
        ("update", None),
        ("same", None),
        ("error", "Appears twice in this file."),
        ("error", "That isn't an email address."),
        ("error", "There's no role called Boss."),
        ("error", "There's no department called Nowhere."),
        ("error", "Extensions are digits only."),
        ("error", SELF),
    ]
    assert result["counts"] == {"new": 1, "update": 1, "same": 1, "error": 6}
    assert [r["line"] for r in result["rows"]] == list(range(2, 11))
    assert result["rows"][0]["values"] == {"Name": "Ola Berg", "Email": "ola@example.com", "Role": "staff",
                                           "Extension": "301", "Departments": "billing; Support"}
    assert count(db, tenant) == before
    assert invites_on == []


def test_a_different_name_for_an_existing_member_is_ignored_and_said(owner_client, tenant, staff):
    result = preview(owner_client, tenant, "Sam Someone,staff@test.com,Staff,,")
    assert statuses(result) == [("same", NAME_BY_PERSON)]


def test_new_rows_get_an_invite_with_their_departments(owner_client, db, tenant, invites_on):
    result = apply(owner_client, tenant, "Ola Berg,Ola@Example.com,Staff,301,billing; support")
    assert result == {"added": 1, "updated": 0, "skipped": 0, "errors": []}
    m = membership_of(db, tenant, "ola@example.com")
    assert m.accepted_at is None and m.departments == ["billing", "support"] and m.extension == "301"
    assert roles.role_of(db, m).key == "staff" and m.user.full_name == "Ola Berg"
    assert [mail["to"] for mail in invites_on] == ["ola@example.com"]


def test_an_admin_giving_owner_is_refused_and_the_rest_apply(admin_client, db, tenant, invites_on):
    lines = ("Big Boss,boss@example.com,Owner,,", "Ola Berg,ola@example.com,Staff,,")
    assert statuses(preview(admin_client, tenant, *lines)) == [("error", CANNOT_GRANT), ("new", None)]
    result = apply(admin_client, tenant, *lines)
    assert result == {"added": 1, "updated": 0, "skipped": 1, "errors": [{"line": 2, "reason": CANNOT_GRANT}]}
    assert membership_of(db, tenant, "boss@example.com") is None
    assert membership_of(db, tenant, "ola@example.com") is not None


def test_an_owners_own_row_is_refused_and_the_rest_apply(owner_client, db, tenant, owner, staff, invites_on):
    result = apply(owner_client, tenant, "Owner,owner@test.com,Admin,,", "Staff,staff@test.com,Receptionist,,")
    assert result == {"added": 0, "updated": 1, "skipped": 1, "errors": [{"line": 2, "reason": SELF}]}
    assert roles.role_of(db, membership_of(db, tenant, "owner@test.com")).key == "owner"
    assert roles.role_of(db, membership_of(db, tenant, "staff@test.com")).key == "receptionist"


def test_without_change_role_updates_are_refused_and_new_rows_apply(inviter_client, db, tenant, staff, invites_on):
    lines = ("Staff,staff@test.com,Receptionist,,", "Ola Berg,ola@example.com,Staff,,")
    assert statuses(preview(inviter_client, tenant, *lines)) == [("error", NO_CHANGE_RIGHT), ("new", None)]
    result = apply(inviter_client, tenant, *lines)
    assert result == {"added": 1, "updated": 0, "skipped": 1, "errors": [{"line": 2, "reason": NO_CHANGE_RIGHT}]}
    assert roles.role_of(db, membership_of(db, tenant, "staff@test.com")).key == "staff"
    assert [mail["to"] for mail in invites_on] == ["ola@example.com"]


def test_a_pending_member_is_updated_never_invited_again(owner_client, db, tenant, pending, invites_on):
    assert statuses(preview(owner_client, tenant, "Pending,pending@test.com,Staff,,")) == [("same", None)]
    before = count(db, tenant)
    result = apply(owner_client, tenant, "Pending,PENDING@test.com,Receptionist,7,support")
    assert result == {"added": 0, "updated": 1, "skipped": 0, "errors": []}
    m = membership_of(db, tenant, "pending@test.com")
    assert roles.role_of(db, m).key == "receptionist" and m.extension == "7" and m.departments == ["support"]
    assert m.accepted_at is None
    assert count(db, tenant) == before
    assert invites_on == []


def test_add_new_only_skips_updates(owner_client, db, tenant, staff, invites_on):
    result = apply(owner_client, tenant, "Staff,staff@test.com,Receptionist,,", "Ola,ola@example.com,Staff,,",
                   mode="add")
    assert result == {"added": 1, "updated": 0, "skipped": 1, "errors": []}
    assert roles.role_of(db, membership_of(db, tenant, "staff@test.com")).key == "staff"


def test_the_import_is_audited_once_with_its_counts(owner_client, db, tenant, staff, invites_on):
    apply(owner_client, tenant, "Ola,ola@example.com,Staff,,", "Staff,staff@test.com,Manager,,",
          "Pat,pat@example.com,Boss,,")
    db.expire_all()
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "import.members")).all()
    assert len(rows) == 1
    assert rows[0].tenant_id == tenant.id
    assert rows[0].details == {"file": "members.csv", "mode": "add_update", "added": 1, "updated": 1, "skipped": 1}
    actions = set(db.scalars(select(AuditEvent.action)))
    assert {"user.invited", "user.role_changed"} <= actions


def test_when_invites_are_unavailable_new_rows_are_errors_and_updates_still_apply(
        owner_client, db, tenant, staff, no_mail_server):
    result = apply(owner_client, tenant, "Ola,ola@example.com,Staff,,", "Staff,staff@test.com,Receptionist,,",
                   "Pat,pat@example.com,Staff,,")
    assert result == {"added": 0, "updated": 1, "skipped": 2,
                      "errors": [{"line": 2, "reason": invites.UNAVAILABLE}, {"line": 4, "reason": invites.UNAVAILABLE}]}
    assert membership_of(db, tenant, "ola@example.com") is None
    assert roles.role_of(db, membership_of(db, tenant, "staff@test.com")).key == "receptionist"


def test_the_last_owner_cannot_be_demoted(super_admin_client, tenant, owner):
    assert statuses(preview(super_admin_client, tenant, "Owner,owner@test.com,Admin,,")) == [("error", LAST_OWNER)]
    result = apply(super_admin_client, tenant, "Owner,owner@test.com,Admin,,")
    assert result["errors"] == [{"line": 2, "reason": LAST_OWNER}]


def test_an_operators_address_is_an_error(owner_client, tenant, super_admin, invites_on):
    result = preview(owner_client, tenant, "Root,root@example.com,Staff,,")
    assert result["rows"][0]["status"] == "error"


def test_template_and_current_list(owner_client, db, tenant, owner, staff, shared_staff, outsider, super_admin):
    make_member(db, tenant, "two@test.com", MemberRole.staff, departments=["billing", "support"], extension="42")
    resp = owner_client.get(url(tenant, "template"))
    assert resp.status_code == 200
    assert list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")))) == [COLUMNS]
    resp = owner_client.get(url(tenant, "current"))
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert rows[0] == COLUMNS
    by_email = {r[1]: r for r in rows[1:]}
    assert set(by_email) == {"owner@test.com", "staff@test.com", "shared@test.com", "two@test.com"}
    assert by_email["two@test.com"] == ["Two", "two@test.com", "Staff", "42", "billing;support"]
    assert by_email["owner@test.com"] == ["Owner", "owner@test.com", "Owner", "", ""]
    # The current list uploads again as nothing to do, your own row included.
    again = owner_client.post(url(tenant, "preview"), headers=H,
                              files={"file": ("members.csv", resp.content, "text/csv")}).json()
    assert {(r["values"]["Email"], r["status"]) for r in again["rows"]} == {
        ("owner@test.com", "same"), ("staff@test.com", "same"), ("shared@test.com", "same"),
        ("two@test.com", "same")}


def test_people_who_cannot_invite_are_refused(manager_client, tenant):
    assert post(manager_client, tenant, "preview", ["Ola,ola@example.com,Staff,,"]).status_code == 403
    assert manager_client.get(url(tenant, "current")).status_code == 403


def test_your_own_unchanged_row_is_no_change_and_never_updated(owner_client, db, tenant, owner, monkeypatch):
    from backend.services import memberships

    assert statuses(preview(owner_client, tenant, "Owner,owner@test.com,Owner,,")) == [("same", None)]
    called = []
    monkeypatch.setattr(memberships, "update_member", lambda *a, **k: called.append(a))
    result = apply(owner_client, tenant, "Owner,owner@test.com,Owner,,")
    assert result == {"added": 0, "updated": 0, "skipped": 0, "errors": []}
    assert called == []


def test_at_most_200_new_members_in_one_file(owner_client, tenant, invites_on):
    lines = [f"Person {i},person{i}@example.com,Staff,," for i in range(1, 202)]
    result = preview(owner_client, tenant, *lines)
    assert result["counts"]["new"] == 200
    assert result["counts"]["error"] == 1
    assert result["rows"][-1]["line"] == 202  # the 201st new row
    assert (result["rows"][-1]["status"], result["rows"][-1]["reason"]) == (
        "error", "Invite at most 200 new members in one file.")
    assert result["over_limit"] == 1


def test_an_inviter_who_cannot_view_members_is_refused(app, db, tenant):
    caps = BUILTIN_ROLES["manager"].caps - {Cap.MEMBERS_VIEW} | {Cap.MEMBERS_INVITE}
    role = Role(tenant_id=tenant.id, name="Blind inviter", description="", is_builtin=False,
                caps=sorted(c.value for c in caps))
    db.add(role)
    db.commit()
    from fastapi.testclient import TestClient

    client = authenticate(TestClient(app), make_member(db, tenant, "blind@test.com", role))
    assert client.get(url(tenant, "current")).status_code == 403
    assert client.get(url(tenant, "template")).status_code == 403
    assert post(client, tenant, "preview", ["Ola,ola@example.com,Staff,,"]).status_code == 403
    assert post(client, tenant, "apply", ["Ola,ola@example.com,Staff,,"], mode="add").status_code == 403


def test_a_row_that_fails_unexpectedly_is_reported_and_the_import_still_audited(
        owner_client, db, tenant, invites_on, monkeypatch):
    from backend.services import memberships

    real = memberships.add_member

    def add_member(db_, scope, background, spec, request=None):
        if spec.email == "boom@example.com":
            raise RuntimeError("database went away")
        return real(db_, scope, background, spec, request)

    monkeypatch.setattr(memberships, "add_member", add_member)
    result = apply(owner_client, tenant, "Ola,ola@example.com,Staff,,", "Boom,boom@example.com,Staff,,",
                   "Pat,pat@example.com,Staff,,")
    assert result == {"added": 2, "updated": 0, "skipped": 1,
                      "errors": [{"line": 3, "reason": "Couldn't save this row. Try again."}]}
    assert membership_of(db, tenant, "ola@example.com") is not None
    assert membership_of(db, tenant, "pat@example.com") is not None
    assert membership_of(db, tenant, "boom@example.com") is None
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "import.members")).all()
    assert len(rows) == 1
    assert rows[0].details["added"] == 2 and rows[0].details["skipped"] == 1
