"""Emailing a call to people on the organisation's staff directory as well as its members.

The server picks the address: the request names a staff-list person by key (their name, spaces collapsed, any case)
and carries the address the dialog showed only as a check. The address sent to comes from the call's own
organisation's staff list. It must be one plain (ASCII) address at a domain that someone who can invite members
(an Owner or Admin) already signs in with, and never at a public email provider: so nobody who edits the staff list,
or changes their own sign-in email, can point a call at an outside address. No transcript and no "View in Keevah"
link: they have no Keevah account.
"""
import pytest

from backend.config import settings
from backend.models import AuditEvent, MemberRole, Membership, Speaker, Transcript, User
from backend.services import email_service, roles
from backend.services.email_service import NO_SERVER, NO_TLS, format_call_email
from tests.conftest import make_call_log, make_member, make_tenant
from tests.test_email_service import H, _no_server_from_env, save_server  # noqa: F401 (fixtures)
from tests.test_share_call import _call

LINK_BASE = "https://app.keevah.ae"
PUBLIC = "{name}'s address is at a public email provider, so a call can't go there. Invite them as a member instead."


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


def listed(client, call) -> dict:
    response = client.get(f"/api/call-logs/{call.id}/staff-recipients")
    assert response.status_code == 200, response.text
    return response.json()


def offered(client, call) -> list[dict]:
    return listed(client, call)["people"]


def share(client, call, *, user_ids=(), staff=(), **extra):
    """staff: (key, the address the dialog showed) each."""
    return client.post(f"/api/call-logs/{call.id}/share", headers=H, json={
        "user_ids": list(user_ids), "staff": [{"key": k, "email": e} for k, e in staff], **extra})


def set_role(db, user, key: str):
    """Give `user` a built-in role in their one organisation."""
    membership = db.query(Membership).filter_by(user_id=user.id).one()
    roles.assign(membership, roles.ensure_builtins(db)[key])
    db.commit()


# ---------------------------------------------------------------- who is offered

def test_staff_with_an_email_at_an_allowed_domain_are_offered(db, tenant, admin, admin_client):
    # admin@test.com is the organisation's one member, and can invite members: test.com is its domain.
    staff_list(db, tenant,
               ("Bob Lee", "bob@test.com"),
               ("Cat Day", "cat@TEST.com"),  # any case
               ("Dee Name", '"Dee" <dee@test.com>'),  # a display name: only the address is kept
               ("No Mail", None),
               ("Blank Mail", ""),
               ("Out Side", "out@evil.example"),
               ("Sub Domain", "sub@mail.test.com"),  # a different domain, however close
               ("Look Alike", "x@test.com.evil.example"),
               # Not one plain address, whatever the end looks like: never offered, so it can't reach the To line.
               ("Two Mails", "evil@evil.example, two@test.com"),
               ("Bad Name", '"Bob" <evil@evil.example>'),
               ("Cr Lf", "crlf@test.com\r\nBcc: evil@evil.example"),
               ("Lf Only", "lf@test.com\nevil@evil.example"),
               ("Admin Twin", "ADMIN@test.com"))  # already a member: listed once, as a member
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == {"people": [
        {"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"},
        {"key": "cat day", "name": "Cat Day", "email": "cat@test.com"},  # as the staff list saves it
        {"key": "dee name", "name": "Dee Name", "email": "dee@test.com"},
    ], "hidden_public": 0, "mode": "domains",  # the default: v1.23.0's rule
        "hidden": {"no_email": 5, "domain": 4, "public": 0, "member": 1, "not_ascii": 0, "off": 0}, "transcripts": False}
    # The members' list is as it was.
    members = admin_client.get(f"/api/call-logs/{call.id}/recipients").json()
    assert [(r["user_id"], r["email"]) for r in members] == [(admin.id, "admin@test.com")]


def test_only_the_domains_of_people_who_can_invite_members_count(db, tenant, super_admin, admin_client):
    make_member(db, tenant, "olive@owned.example", MemberRole.owner)  # can invite: counts
    make_member(db, tenant, "mia@managed.example", MemberRole.manager)  # can't invite
    make_member(db, tenant, "sam@staffed.example", MemberRole.staff)
    receptionist = make_member(db, tenant, "rae@desk.example", MemberRole.staff)
    set_role(db, receptionist, "receptionist")
    make_member(db, tenant, "gone@left.example", MemberRole.admin, is_active=False)
    make_member(db, tenant, "invited@pending.example", MemberRole.admin, accepted=False)
    off = make_member(db, tenant, "off@switched.example", MemberRole.admin)
    off.is_active = False  # the account itself is switched off
    make_member(db, make_tenant(db, "Other", "other"), "them@other.example", MemberRole.admin)
    staff_list(db, tenant,
               ("Owned Pal", "pal@Owned.Example"),
               ("Managed Pal", "pal@managed.example"),
               ("Staffed Pal", "pal@staffed.example"),
               ("Desk Pal", "pal@desk.example"),
               ("Gone Pal", "pal@left.example"),
               ("Invited Pal", "pal@pending.example"),
               ("Off Pal", "pal@switched.example"),
               ("Other Pal", "pal@other.example"),  # another organisation's admin's domain
               ("Root Pal", "pal@example.com"),  # the operator's domain (root@example.com)
               ("Test Pal", "pal@test.com"))  # the admin fixture's
    call = make_call_log(db, tenant)
    assert [p["name"] for p in offered(admin_client, call)] == ["Owned Pal", "Test Pal"]


def test_a_member_who_changes_their_own_email_opens_no_domain(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    mia = make_member(db, tenant, "mia@test.com", MemberRole.manager)
    staff_list(db, tenant, ("Eve Vil", "eve@evil.example"))
    mia.email = "mia@evil.example"  # a Manager points their own sign-in at a mailbox they control
    db.commit()
    call = make_call_log(db, tenant)
    assert offered(admin_client, call) == []
    response = share(admin_client, call, staff=[("eve vil", "eve@evil.example")])
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Eve Vil's email address isn't at one of this organisation's domains, so the call can't go there.")
    # Once they can invite members, their domain is one they could already reach.
    set_role(db, mia, "admin")
    assert [p["email"] for p in offered(admin_client, call)] == ["eve@evil.example"]
    assert mail == []


def test_staff_at_a_public_email_provider_are_never_offered(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    make_member(db, tenant, "boss@gmail.com", MemberRole.owner)  # can invite, but gmail.com is everyone's
    make_member(db, tenant, "eve@x.gmail.com", MemberRole.admin)  # and so is any part of it
    staff_list(db, tenant,
               ("Gee Mail", "gee@GMAIL.com"),
               ("Oh Look", "o@outlook.com"),
               ("Em Ae", "em@eim.ae"),
               ("Sub Gee", "sub@x.gmail.com"),
               ("Bee Tee", "bt@btinternet.com"),  # an internet provider's mailboxes
               ("Duck Duck", "dd@duck.com"),  # a relay: any address behind it
               ("Boss Twin", "boss@gmail.com"),  # a member: listed as one, not counted as hidden
               ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    assert listed(admin_client, call) == {
        "people": [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}], "hidden_public": 6, "mode": "domains",
        "hidden": {"no_email": 0, "domain": 0, "public": 6, "member": 1, "not_ascii": 0, "off": 0}, "transcripts": False}
    for key, name, address in (("gee mail", "Gee Mail", "gee@gmail.com"), ("oh look", "Oh Look", "o@outlook.com"),
                               ("sub gee", "Sub Gee", "sub@x.gmail.com")):
        response = share(admin_client, call, staff=[(key, address)])
        assert response.status_code == 422
        assert response.json()["detail"] == PUBLIC.format(name=name)
    assert mail == []


def test_the_public_providers_are_the_agreed_list():
    from backend.services.email_domains import PUBLIC_EMAIL_DOMAINS, is_public_domain

    assert len(PUBLIC_EMAIL_DOMAINS) == 107
    assert {"gmail.com", "outlook.com", "hotmail.co.uk", "yahoo.co.in", "proton.me", "qq.com", "naver.com",
            "emirates.net.ae", "eim.ae",
            "outlook.jp", "hotmail.com.au", "live.nl", "yahoo.com.br", "gmx.us", "btinternet.com", "comcast.net",
            "orange.fr", "t-online.de", "rogers.com", "duck.com", "privaterelay.appleid.com", "addy.io",
            "posteo.de"} <= PUBLIC_EMAIL_DOMAINS
    assert all(d == d.lower() and d.isascii() and "@" not in d for d in PUBLIC_EMAIL_DOMAINS)
    # A listed domain, or any part of one; nothing that merely ends the same way.
    for public in ("gmail.com", "x.gmail.com", "a.b.gmail.com", "GMAIL.COM", "relay.duck.com"):
        assert is_public_domain(public), public
    for private in ("notgmail.com", "gmail.com.evil.example", "acme.com", "xgmail.com", "test.com", "gmail"):
        assert not is_public_domain(private), private


@pytest.mark.parametrize("address", ["pat@straße.example", "pat@xn--strae-oqa.example", "pät@strasse.example"])
def test_an_address_that_isnt_plain_ascii_is_refused(db, tenant, super_admin, admin_client, mail, address):
    # straße.example folds to strasse.example under casefold(): it must not pass as the member's domain.
    save_server(db, super_admin)
    make_member(db, tenant, "ann@strasse.example", MemberRole.admin)
    staff_list(db, tenant, ("Pat Kay", address), ("Pat Ok", "ok@strasse.example"))
    call = make_call_log(db, tenant)
    assert [p["name"] for p in offered(admin_client, call)] == ["Pat Ok"]
    response = share(admin_client, call, staff=[("pat kay", "pat@strasse.example")])
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Pat Kay's email address has accented or non-Latin letters")
    assert mail == []


def test_the_gate_compares_plain_ascii_domains_only(db, tenant):
    """The layers under the rules above, each on its own."""
    from backend.routers.call_logs import _domain, _members, _StaffGate

    assert _domain("pat@STRASSE.example") == "strasse.example"
    assert _domain("pat@straße.example") == "straße.example"  # lower(), never casefold()
    for raw in ("pat@straße.example", "pat@xn--strae-oqa.example", "pät@strasse.example"):
        assert _StaffGate.address({"name": "Pat", "email": raw}) is None
    assert _StaffGate.address({"name": "Pat", "email": '"Pat" <pat@strasse.example>'}) == "pat@strasse.example"
    make_member(db, tenant, "boss@gmail.com", MemberRole.owner)
    make_member(db, tenant, "ann@strasse.example", MemberRole.admin)
    make_member(db, tenant, "mia@managed.example", MemberRole.manager)
    gate = _StaffGate(db, _members(db, tenant.id), "domains")
    assert gate.domains == {"strasse.example"}  # gmail.com is everyone's; a Manager can't invite
    assert gate.member_emails == {"boss@gmail.com", "ann@strasse.example", "mia@managed.example"}


def test_staff_lists_never_cross_organisations(db, tenant, super_admin, admin_client, super_admin_client, mail):
    save_server(db, super_admin)
    other = make_tenant(db, "Other", "other")
    make_member(db, other, "them@other.example", MemberRole.admin)
    staff_list(db, other, ("Bob Lee", "bob@other.example"), ("Eve Ray", "eve@other.example"))
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    ours, foreign = make_call_log(db, tenant), make_call_log(db, other)

    assert offered(admin_client, ours) == [{"key": "bob lee", "name": "Bob Lee", "email": "bob@test.com"}]
    assert admin_client.get(f"/api/call-logs/{foreign.id}/staff-recipients").status_code == 404
    assert share(admin_client, foreign, staff=[("bob lee", "bob@other.example")]).status_code == 404
    response = share(admin_client, ours, staff=[("eve ray", "eve@other.example")])  # only on the other list
    assert response.status_code == 422 and "isn't in this organisation's staff list" in response.json()["detail"]
    # The same key with the other organisation's address: our Bob's address differs, so nothing goes anywhere.
    response = share(admin_client, ours, staff=[("bob lee", "bob@other.example")])
    assert response.status_code == 409
    assert mail == []

    # An operator sees each call's own organisation's list, and the same key goes to that organisation's person.
    assert [p["email"] for p in offered(super_admin_client, foreign)] == ["bob@other.example", "eve@other.example"]
    assert [p["email"] for p in offered(super_admin_client, ours)] == ["bob@test.com"]
    assert share(super_admin_client, ours, staff=[("eve ray", "eve@other.example")]).status_code == 422
    assert share(super_admin_client, ours, staff=[("bob lee", "bob@test.com")]).json()["sent"] == ["bob@test.com"]
    assert share(super_admin_client, foreign,
                 staff=[("bob lee", "bob@other.example")]).json()["sent"] == ["bob@other.example"]
    assert [m["to"] for m in mail] == ["bob@test.com", "bob@other.example"]


def test_viewers_and_managers_cant_list_or_email_staff(db, tenant, viewer_client, manager_client, mail):
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    for client in (viewer_client, manager_client):
        assert client.get(f"/api/call-logs/{call.id}/staff-recipients").status_code == 403
        assert share(client, call, staff=[("bob lee", "bob@test.com")]).status_code == 403
    assert mail == []


# ---------------------------------------------------------------- sending

def test_a_staff_person_gets_the_call_at_the_staff_list_address_without_a_link(
        db, tenant, super_admin, admin, admin_client, mail, links):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    # No other field is taken, an address least of all: the key names the person, the address is only a check.
    response = share(admin_client, call, user_ids=[admin.id], staff=[("bob lee", "bob@test.com")],
                     to="leak@evil.example", email="leak@evil.example", emails=["leak@evil.example"])
    assert response.status_code == 422
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={
        "staff": [{"key": "bob lee", "email": "bob@test.com", "to": "leak@evil.example"}]})
    assert response.status_code == 422
    assert mail == []
    # Exactly what the dialog sends.
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={
        "user_ids": [admin.id], "staff": [{"key": "bob lee", "email": "bob@test.com"}],
        "details": True, "summary": True, "transcript": False})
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
                             "staff": ["bob@test.com"]}


def test_the_address_in_the_request_is_only_a_check(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    changed = {"code": "staff_email_changed", "message": "Bob Lee's email address changed: check and send again."}
    for shown in ("leak@evil.example", "bob@test.co", "BOB@test.com"):
        response = share(admin_client, call, staff=[("bob lee", shown)])
        assert response.status_code == 409, shown
        assert response.json()["detail"] == changed
    # The staff list changes after the dialog showed it: still eligible, but not what the sender saw.
    staff_list(db, tenant, ("Bob Lee", "robert@test.com"))
    response = share(admin_client, call, staff=[("bob lee", "bob@test.com")])
    assert response.status_code == 409 and response.json()["detail"] == changed
    assert mail == []
    assert share(admin_client, call, staff=[("bob lee", "robert@test.com")]).json()["sent"] == ["robert@test.com"]
    assert [m["to"] for m in mail] == ["robert@test.com"]
    # Each pick needs both, and the address has a sane length.
    for pick in ({"key": "bob lee"}, {"email": "robert@test.com"}, {"key": "bob lee", "email": ""},
                 {"key": "bob lee", "email": "x" * 321}, "bob lee"):
        response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"staff": [pick]})
        assert response.status_code == 422, pick
    assert len(mail) == 1


def test_a_key_is_read_as_the_staff_list_reads_names(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@TEST.com"))  # an old list: shown and sent as the staff list saves it now
    call = make_call_log(db, tenant)
    assert offered(admin_client, call)[0]["email"] == "bob@test.com"
    picks = [("bob lee", "bob@test.com"), ("  BOB   Lee ", "bob@test.com"), ("Bob Lee", "bob@test.com")]
    response = share(admin_client, call, staff=picks)
    assert response.status_code == 200 and response.json()["sent"] == ["bob@test.com"]
    assert [m["to"] for m in mail] == ["bob@test.com"]  # one email each


def test_a_forged_key_is_refused(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    for key in ("nobody", "bob", "bob@test.com", "leak@evil.example", "   "):
        response = share(admin_client, call, staff=[(key, "bob@test.com")])
        assert response.status_code == 422, key
        assert response.json()["detail"] == "Someone you picked isn't in this organisation's staff list."
    for key in ("", "x" * 201):  # not a key at all
        assert share(admin_client, call, staff=[(key, "bob@test.com")]).status_code == 422
    assert share(admin_client, call, staff=[(7, "bob@test.com")]).status_code == 422
    # One forged key stops the whole send, members included.
    assert share(admin_client, call, staff=[("bob lee", "bob@test.com"), ("nobody", "x@test.com")]).status_code == 422
    # The old field isn't a way in either: it names nobody.
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"staff_keys": ["bob lee"]})
    assert response.status_code == 422
    assert mail == []


@pytest.mark.parametrize("change", ["outside", "no_email", "two_addresses", "display_name_outside", "crlf",
                                    "idn", "public", "domain_left", "lost_invite", "member_moved", "now_a_member"])
def test_a_person_who_no_longer_qualifies_is_refused_at_send_time(db, tenant, super_admin, admin_client, mail, change):
    save_server(db, super_admin)
    ann = make_member(db, tenant, "ann@partner.example", MemberRole.admin)
    staff_list(db, tenant, ("Pat Kay", "pat@partner.example"))
    call = make_call_log(db, tenant)
    assert [p["key"] for p in offered(admin_client, call)] == ["pat kay"]
    # Something changes between opening the dialog and sending.
    stored = {"outside": "pat@evil.example", "no_email": None,
              "two_addresses": "evil@evil.example, pat@partner.example",
              "display_name_outside": '"pat@partner.example" <evil@evil.example>',
              "crlf": "pat@partner.example\r\nBcc: evil@evil.example", "idn": "pat@pärtner.example",
              "public": "pat@gmail.com"}
    if change in stored:
        staff_list(db, tenant, ("Pat Kay", stored[change]))
    elif change == "domain_left":  # the one Admin at partner.example leaves
        db.query(Membership).filter_by(user_id=ann.id).update({"is_active": False})
        db.commit()
    elif change == "lost_invite":  # ...or stays, but can't invite members any more
        set_role(db, ann, "manager")
    elif change == "member_moved":  # ...or moves their own sign-in elsewhere
        db.query(User).filter_by(id=ann.id).update({"email": "ann@elsewhere.example"})
        db.commit()
    else:
        make_member(db, tenant, "PAT@partner.example", MemberRole.staff)
    response = share(admin_client, call, staff=[("pat kay", "pat@partner.example")])
    assert response.status_code == 422, response.text
    assert response.json()["detail"].startswith("Pat Kay")
    assert mail == []
    assert offered(admin_client, call) == []


def test_a_staff_person_is_never_sent_the_transcript(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"), ("Cy Ray", "cy@test.com"))
    tenant.email_include_transcript = True  # the organisation's own setting doesn't matter here
    call = make_call_log(db, tenant)
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="My card number is 4111"))
    db.commit()
    bob, cy = ("bob lee", "bob@test.com"), ("cy ray", "cy@test.com")
    response = share(admin_client, call, user_ids=[admin.id], staff=[bob], transcript=True)
    assert response.status_code == 422
    assert response.json()["detail"] == ("Bob Lee isn't a Keevah member, so they can't be sent a transcript. "
                                         "Untick Transcript, or leave them out.")
    response = share(admin_client, call, staff=[bob, cy], transcript=True)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Bob Lee, Cy Ray aren't Keevah members")
    assert mail == []
    assert share(admin_client, call, staff=[bob]).status_code == 200
    assert "4111" not in mail[-1]["text"] and "4111" not in mail[-1]["html"]


def test_nothing_goes_to_staff_without_encryption_or_a_server(db, tenant, super_admin, admin_client, mail):
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    response = share(admin_client, call, staff=[("bob lee", "bob@test.com")])
    assert response.status_code == 409 and NO_SERVER in response.json()["detail"]
    save_server(db, super_admin, smtp_use_tls=False)
    response = share(admin_client, call, staff=[("bob lee", "bob@test.com")])
    assert response.status_code == 409 and response.json()["detail"] == NO_TLS
    assert mail == []
    assert db.query(AuditEvent).filter_by(action="call_logs.shared").count() == 0


def test_sending_to_staff_is_rate_limited(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = make_call_log(db, tenant)
    codes = [share(admin_client, call, staff=[("bob lee", "bob@test.com")]).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    assert len(mail) == 10


def test_at_least_one_and_at_most_ten_people_in_all(db, tenant, super_admin, admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, *[(f"Person {chr(65 + i)}", f"p{i}@test.com") for i in range(10)])
    call = make_call_log(db, tenant)
    picks = [(p["key"], p["email"]) for p in offered(admin_client, call)]
    assert len(picks) == 10
    assert share(admin_client, call).status_code == 422  # nobody
    assert share(admin_client, call, user_ids=[admin.id], staff=picks).status_code == 422  # eleven
    assert share(admin_client, call, staff=[*picks, ("person a", "p0@test.com")]).status_code == 422
    assert mail == []
    assert share(admin_client, call, staff=picks).status_code == 200
    assert len(mail) == 10


def test_members_alone_still_work_without_staff(db, tenant, super_admin, admin, admin_client, mail):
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
