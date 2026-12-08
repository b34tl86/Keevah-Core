"""Emailing a call to people on the organisation's staff directory as well as its members.

The server picks the address: the request names a staff-list person by key (their name, spaces collapsed, any case),
and the address comes from the call's own organisation's staff list. Only addresses at a domain one of its members
who can sign in uses are offered or accepted, so nobody who edits the staff list can point a call at an outside
address. No transcript and no "View in Keevah" link: they have no Keevah account.
"""
import pytest

from backend.config import settings
from backend.models import AuditEvent, MemberRole, Membership, Speaker, Transcript
from backend.services import email_service
from backend.services.email_service import NO_SERVER, NO_TLS, format_call_email
from tests.conftest import make_call_log, make_member, make_tenant
from tests.test_email_service import H, _no_server_from_env, save_server  # noqa: F401 (fixtures)
from tests.test_share_call import _call

LINK_BASE = "https://app.keevah.ae"


@pytest.fixture
def mail(monkeypatch):
    """Emails that would have been sent, with their HTML."""
    sent = []

    def fake_send(config, to, subject, text, html, timeout=12, **kwargs):
        sent.append({"to": to, "subject": subject, "text": text, "html": html})
        return True, "Email sent successfully"

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    return sent


@pytest.fixture
def links(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", LINK_BASE)


def staff_list(db, tenant, *people: tuple[str, str | None]):
    """The organisation's staff directory, as saved: (name, email) each."""
    tenant.staff_directory = [{"name": name, "extension": f"2{i:02d}", "department": None, "email": email}
                              for i, (name, email) in enumerate(people)]
    db.commit()


def listed(client, call):
    response = client.get(f"/api/call-logs/{call.id}/staff-recipients")
    assert response.status_code == 200, response.text
    return response.json()


def share(client, call, *, user_ids=(), staff_keys=(), **extra):
    return client.post(f"/api/call-logs/{call.id}/share", headers=H,
                       json={"user_ids": list(user_ids), "staff_keys": list(staff_keys), **extra})


# ---------------------------------------------------------------- who is offered

def test_staff_with_an_email_at_the_organisations_domain_are_offered(db, tenant, admin, admin_client):
    # admin@test.com is the organisation's one member: test.com is its domain.
    staff_list(db, tenant,
               ("Bob Lee", "bob@test.com"),
               ("Cat Day", "cat@TEST.com"),  # any case
               ("No Mail", None),
               ("Blank Mail", ""),
               ("Out Side", "out@gmail.com"),
               ("Sub Domain", "sub@mail.test.com"),  # a different domain, however close
               ("Look Alike", "x@test.com.evil.example"),
               # Not one address, whatever the end looks like: never offered, so it can't reach the To line.
               ("Two Mails", "evil@evil.example, two@test.com"),
               ("Admin Twin", "ADMIN@test.com"))  # already a member: listed once, as a member
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == [
        {"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"},
        {"key": "cat day", "name": "Cat Day", "email": "cat@test.com"},  # as the staff list saves it
    ]
    # The members' list is as it was.
    members = admin_client.get(f"/api/call-logs/{call.id}/recipients").json()
    assert [(r["user_id"], r["email"]) for r in members] == [(admin.id, "admin@test.com")]


def test_only_the_domains_of_members_who_can_sign_in_count(db, tenant, super_admin, admin_client):
    make_member(db, tenant, "gone@left.example", MemberRole.staff, is_active=False)
    make_member(db, tenant, "invited@pending.example", MemberRole.staff, accepted=False)
    off = make_member(db, tenant, "off@switched.example", MemberRole.staff)
    off.is_active = False  # the account itself is switched off
    make_member(db, make_tenant(db, "Other", "other"), "them@other.example", MemberRole.admin)
    make_member(db, tenant, "ann@partner.example", MemberRole.manager)
    staff_list(db, tenant,
               ("Gone Pal", "pal@left.example"),
               ("Invited Pal", "pal@pending.example"),
               ("Off Pal", "pal@switched.example"),
               ("Other Pal", "pal@other.example"),  # another organisation's member's domain
               ("Root Pal", "pal@example.com"),  # the super admin's domain (root@example.com)
               ("Partner Pal", "pal@Partner.Example"))
    call = make_call_log(db, tenant)
    assert [p["name"] for p in listed(admin_client, call)] == ["Partner Pal"]


def test_staff_lists_never_cross_organisations(db, tenant, super_admin, admin_client, super_admin_client, mail):
    save_server(db, super_admin)
    other = make_tenant(db, "Other", "other")
    make_member(db, other, "them@other.example", MemberRole.admin)
    staff_list(db, other, ("Bob Lee", "bob@other.example"), ("Eve Ray", "eve@other.example"))
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    ours, foreign = make_call_log(db, tenant), make_call_log(db, other)

    assert listed(admin_client, ours) == [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}]
    assert admin_client.get(f"/api/call-logs/{foreign.id}/staff-recipients").status_code == 404
    assert share(admin_client, foreign, staff_keys=["bob lee"]).status_code == 404
    response = share(admin_client, ours, staff_keys=["eve ray"])  # only on the other organisation's list
    assert response.status_code == 422 and "isn't in this organisation's staff list" in response.json()["detail"]
    assert mail == []

    # An operator sees each call's own organisation's list, and the same key goes to that organisation's person.
    assert [p["email"] for p in listed(super_admin_client, foreign)] == ["bob@other.example", "eve@other.example"]
    assert [p["email"] for p in listed(super_admin_client, ours)] == ["bob@test.com"]
    assert share(super_admin_client, ours, staff_keys=["eve ray"]).status_code == 422
    assert share(super_admin_client, ours, staff_keys=["bob lee"]).json()["sent"] == ["bob@test.com"]
    assert share(super_admin_client, foreign, staff_keys=["bob lee"]).json()["sent"] == ["bob@other.example"]
    assert [m["to"] for m in mail] == ["bob@test.com", "bob@other.example"]


def test_viewers_and_managers_cant_list_or_email_staff(db, tenant, viewer_client, manager_client, mail):
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    for client in (viewer_client, manager_client):
        assert client.get(f"/api/call-logs/{call.id}/staff-recipients").status_code == 403
        assert share(client, call, staff_keys=["bob lee"]).status_code == 403
    assert mail == []


# ---------------------------------------------------------------- sending

def test_a_staff_person_gets_the_call_at_the_staff_list_address_without_a_link(
        db, tenant, super_admin, admin, admin_client, mail, links):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    # An address in the request goes nowhere: there is no field for one, and the key is all that names the person.
    response = share(admin_client, call, user_ids=[admin.id], staff_keys=["bob lee"],
                     to="leak@evil.example", email="leak@evil.example", emails=["leak@evil.example"])
    assert response.status_code == 200, response.text
    assert response.json() == {"sent": ["admin@test.com", "bob@test.com"], "failed": []}
    member, person = mail
    assert (member["to"], person["to"]) == ("admin@test.com", "bob@test.com")
    call_link = f"{LINK_BASE}/call-logs/{call.id}"
    for body in (member["text"], member["html"]):
        assert call_link in body and "View in Keevah" in body
    for body in (person["text"], person["html"]):
        assert call_link not in body and "View in Keevah" not in body and LINK_BASE not in body
    assert "John Smith" in person["text"] and "Asked about an invoice." in person["text"]  # details and summary
    assert "Sent by Admin from Keevah" in person["text"]
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.shared").all()
    assert (event.tenant_id, event.target_id) == (tenant.id, str(call.id))
    assert event.details == {"to": ["admin@test.com", "bob@test.com"], "parts": ["details", "summary"],
                             "staff": ["bob lee"]}


def test_a_key_is_read_as_the_staff_list_reads_names(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@TEST.com"))  # an old list: sent as the staff list saves it now
    call = make_call_log(db, tenant)
    response = share(admin_client, call, staff_keys=["bob lee", "  BOB   Lee ", "Bob Lee"])
    assert response.status_code == 200 and response.json()["sent"] == ["bob@test.com"]
    assert [m["to"] for m in mail] == ["bob@test.com"]  # one email each


def test_a_forged_key_is_refused(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    for key in ("nobody", "bob", "bob@test.com", "leak@evil.example", "   "):
        response = share(admin_client, call, staff_keys=[key])
        assert response.status_code == 422, key
        assert response.json()["detail"] == "Someone you picked isn't in this organisation's staff list."
    for key in ("", "x" * 201):  # not a key at all
        assert share(admin_client, call, staff_keys=[key]).status_code == 422
    assert share(admin_client, call, staff_keys=[7]).status_code == 422
    # One forged key stops the whole send, members included.
    assert share(admin_client, call, staff_keys=["bob lee", "nobody"]).status_code == 422
    assert mail == []


@pytest.mark.parametrize("change", ["outside", "no_email", "two_addresses", "domain_left", "now_a_member"])
def test_a_person_who_no_longer_qualifies_is_refused_at_send_time(db, tenant, super_admin, admin_client, mail, change):
    save_server(db, super_admin)
    ann = make_member(db, tenant, "ann@partner.example", MemberRole.manager)
    staff_list(db, tenant, ("Pat Kay", "pat@partner.example"))
    call = make_call_log(db, tenant)
    assert [p["key"] for p in listed(admin_client, call)] == ["pat kay"]
    # Something changes between opening the dialog and sending.
    if change == "outside":
        staff_list(db, tenant, ("Pat Kay", "pat@evil.example"))
    elif change == "no_email":
        staff_list(db, tenant, ("Pat Kay", None))
    elif change == "two_addresses":
        staff_list(db, tenant, ("Pat Kay", "evil@evil.example, pat@partner.example"))
    elif change == "domain_left":  # the one member at partner.example leaves
        db.query(Membership).filter_by(user_id=ann.id).update({"is_active": False})
        db.commit()
    else:
        make_member(db, tenant, "PAT@partner.example", MemberRole.staff)
    response = share(admin_client, call, staff_keys=["pat kay"])
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Pat Kay")
    assert mail == []
    assert listed(admin_client, call) == []


def test_a_staff_person_is_never_sent_the_transcript(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"), ("Cy Ray", "cy@test.com"))
    tenant.email_include_transcript = True  # the organisation's own setting doesn't matter here
    call = make_call_log(db, tenant)
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="My card number is 4111"))
    db.commit()
    response = share(admin_client, call, user_ids=[admin.id], staff_keys=["bob lee"], transcript=True)
    assert response.status_code == 422
    assert response.json()["detail"] == ("Bob Lee isn't a Keevah member, so they can't be sent a transcript. "
                                         "Untick Transcript, or leave them out.")
    response = share(admin_client, call, staff_keys=["bob lee", "cy ray"], transcript=True)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Bob Lee, Cy Ray aren't Keevah members")
    assert mail == []
    assert share(admin_client, call, staff_keys=["bob lee"]).status_code == 200
    assert "4111" not in mail[-1]["text"] and "4111" not in mail[-1]["html"]


def test_nothing_goes_to_staff_without_encryption_or_a_server(db, tenant, super_admin, admin_client, mail):
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    response = share(admin_client, call, staff_keys=["bob lee"])
    assert response.status_code == 409 and NO_SERVER in response.json()["detail"]
    save_server(db, super_admin, smtp_use_tls=False)
    response = share(admin_client, call, staff_keys=["bob lee"])
    assert response.status_code == 409 and response.json()["detail"] == NO_TLS
    assert mail == []
    assert db.query(AuditEvent).filter_by(action="call_logs.shared").count() == 0


def test_sending_to_staff_is_rate_limited(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    codes = [share(admin_client, call, staff_keys=["bob lee"]).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    assert len(mail) == 10


def test_at_least_one_and_at_most_ten_people_in_all(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, *[(f"Person {chr(65 + i)}", f"p{i}@test.com") for i in range(10)])
    call = make_call_log(db, tenant)
    keys = [p["key"] for p in listed(admin_client, call)]
    assert len(keys) == 10
    assert share(admin_client, call).status_code == 422  # nobody
    assert share(admin_client, call, user_ids=[admin.id], staff_keys=keys).status_code == 422  # eleven
    assert share(admin_client, call, staff_keys=[*keys, "person a"]).status_code == 422
    assert mail == []
    assert share(admin_client, call, staff_keys=keys).status_code == 200
    assert len(mail) == 10


def test_members_alone_still_work_without_staff_keys(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"user_ids": [admin.id]})
    assert response.status_code == 200 and response.json()["sent"] == ["admin@test.com"]
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.shared").all()
    assert event.details == {"to": ["admin@test.com"], "parts": ["details", "summary"]}  # the shape it always had


# ---------------------------------------------------------------- the email itself

def test_the_link_can_be_left_out(links):
    tenant, log = _call()
    _, text, html = format_call_email(tenant, log)
    assert f"{LINK_BASE}/call-logs/7" in text and f"{LINK_BASE}/call-logs/7" in html  # as it always was
    _, text, html = format_call_email(tenant, log, link=False, sent_by="Ann")
    for body in (text, html):
        assert "View in Keevah" not in body and LINK_BASE not in body
        assert "Wants a refund." in body and "Jane Roe" in body  # everything else stays
