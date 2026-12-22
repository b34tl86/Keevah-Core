"""Contacts hold more than a name and number (#68): company, email, job title, notes, how to say the name, labelled
other numbers, and being kept permanently."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.models import AuditEvent, Contact, MemberRole
from backend.services import contacts
from tests.conftest import authenticate, make_member, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
JOHANN = {"name": "Johann Weber", "number": "0501111111", "company": "Weber GmbH", "email": "johann@weber.de",
          "job_title": "Buyer", "notes": "Prefers morning calls", "say_as": "Yohann",
          "other_numbers": [{"number": "042222222", "label": "office"}]}


def _url(tenant, tail=""):
    return f"/api/tenants/{tenant.id}/contacts{tail}"


def _audit(db, action):
    db.expire_all()
    return [e for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action == action]


def _error_field(response):
    return response.json()["detail"][0]["loc"][-1]


def _add(client, tenant, **body):
    r = client.post(_url(tenant), json=body, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_a_contact_holds_company_email_title_notes_and_labelled_numbers(admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    assert c["kept"] is True and c["other_numbers"] == [{"number": "+97142222222", "label": "office"}]
    assert (c["company"], c["say_as"], c["email"]) == ("Weber GmbH", "Yohann", "johann@weber.de")
    assert (c["job_title"], c["notes"], c["suggested_say_as"]) == ("Buyer", "Prefers morning calls", None)


def test_blank_details_are_none_and_a_contact_can_be_added_unkept(admin_client, tenant):
    c = _add(admin_client, tenant, name="A", number="0501111111", company="  ", notes="", kept=False)
    assert (c["company"], c["notes"], c["kept"], c["other_numbers"]) == (None, None, False, [])


def test_a_call_from_an_other_number_is_recognised_as_the_contact(db, admin_client, tenant):
    _add(admin_client, tenant, **JOHANN)
    assert contacts.by_number(db, tenant.id, "+97142222222").name == "Johann Weber"


@pytest.mark.parametrize("field,value", [("email", "not-an-email"), ("say_as", "Yo4nn"), ("say_as", "Y" * 61),
                                         ("company", "x" * 121), ("job_title", "x" * 81), ("notes", "x" * 1001)])
def test_bad_details_are_refused_on_their_field(admin_client, tenant, field, value):
    r = admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111", field: value}, headers=H)
    assert r.status_code == 422 and _error_field(r) == field


def test_the_messages_say_what_to_do(admin_client, tenant):
    r = admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111", "email": "x"}, headers=H)
    assert r.json()["detail"][0]["msg"] == "Enter an email address like name@example.com"
    r = admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111", "say_as": "Y0"}, headers=H)
    assert r.json()["detail"][0]["msg"] == "Use letters only, as it should sound, for example Yohann"


def test_say_as_takes_letters_of_any_script_and_names_with_marks():
    assert contacts.say_as_problem("Yohann") is None
    assert contacts.say_as_problem("Jean-Luc O'Neil") is None
    assert contacts.say_as_problem("محمد") is None
    assert contacts.say_as_problem("Yo.") and contacts.say_as_problem("") and contacts.say_as_problem("-Yo")


def test_an_other_number_already_saved_for_someone_else_is_refused(admin_client, tenant):
    _add(admin_client, tenant, name="Sara", number="0507654321")
    r = admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111",
                                              "other_numbers": [{"number": "050 765 4321"}]}, headers=H)
    assert r.status_code == 422 and _error_field(r) == "other_numbers.0"
    assert r.json()["detail"][0]["msg"] == "This number is already saved for Sara"


def test_an_other_number_may_not_repeat_the_main_one_or_itself_or_pass_four(admin_client, tenant):
    def post(numbers):
        return admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111", "other_numbers":
                                                     [{"number": n} for n in numbers]}, headers=H)
    assert _error_field(post(["050 111 1111"])) == "other_numbers.0"
    assert _error_field(post(["042222222", "04 222 2222"])) == "other_numbers.1"
    five = post(["0422222221", "0422222222", "0422222223", "0422222224", "0422222225"])
    assert five.status_code == 422 and five.json()["detail"][0]["msg"] == "Up to 4 other numbers"
    assert _error_field(post(["abc"])) == "other_numbers.0"


def test_editing_keeps_what_isnt_sent_and_keeping_goes_through_put(db, admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    r = admin_client.put(_url(tenant, f"/{c['id']}"), json={"name": "Johann Weber", "number": "0501111111",
                                                            "kept": False}, headers=H)
    assert r.status_code == 200
    assert r.json()["kept"] is False and r.json()["company"] == "Weber GmbH"
    assert r.json()["other_numbers"] == [{"number": "+97142222222", "label": "office"}]  # not sent: unchanged
    again = admin_client.put(_url(tenant, f"/{c['id']}"), json={"name": "Johann Weber", "number": "0501111111"},
                             headers=H)
    assert again.json()["kept"] is False  # not sent: unchanged
    assert _audit(db, "contact.updated")[0].details["kept"] is False


def test_a_put_with_only_name_and_number_changes_none_of_the_details(admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    r = admin_client.put(_url(tenant, f"/{c['id']}"), json={"name": "Johann Weber", "number": "0501111111"}, headers=H)
    assert r.status_code == 200 and r.json() == c


def test_only_a_detail_that_is_sent_blank_or_null_is_cleared(admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    r = admin_client.put(_url(tenant, f"/{c['id']}"), json={"name": "Johann Weber", "number": "0501111111",
                                                            "company": None, "notes": "  "}, headers=H).json()
    assert (r["company"], r["notes"], r["email"], r["say_as"]) == (None, None, "johann@weber.de", "Yohann")


@pytest.mark.parametrize("send_numbers", [False, True])
def test_moving_the_main_number_onto_an_other_number_does_not_leave_it_in_both(db, admin_client, tenant, send_numbers):
    c = _add(admin_client, tenant, **JOHANN)
    body = {"name": "Johann Weber", "number": "042222222"}
    if send_numbers:
        body["other_numbers"] = [{"number": "042222222", "label": "office"}, {"number": "0503333333", "label": "home"}]
    r = admin_client.put(_url(tenant, f"/{c['id']}"), json=body, headers=H)
    assert r.status_code == 200 and r.json()["number"] == "+97142222222"
    others = [o["number"] for o in r.json()["other_numbers"]]
    assert "+97142222222" not in others
    db.expire_all()
    assert "+97142222222" not in (db.get(Contact, c["id"]).number_labels or {})


def test_an_email_over_254_characters_is_refused(admin_client, tenant):
    r = admin_client.post(_url(tenant), json={"name": "A", "number": "0501111111",
                                              "email": "a" * 250 + "@x.com"}, headers=H)
    assert r.status_code == 422 and _error_field(r) == "email"


def test_the_labels_can_change_and_numbers_can_be_removed(admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    put = {"name": "Johann Weber", "number": "0501111111", "other_numbers": [{"number": "042222222", "label": "home"}]}
    assert admin_client.put(_url(tenant, f"/{c['id']}"), json=put, headers=H).json()["other_numbers"] == [
        {"number": "+97142222222", "label": "home"}]
    put["other_numbers"] = []
    assert admin_client.put(_url(tenant, f"/{c['id']}"), json=put, headers=H).json()["other_numbers"] == []


def test_keeping_many_contacts_at_once_is_one_audit_line_and_ignores_other_orgs(db, admin_client, tenant):
    a = _add(admin_client, tenant, name="A", number="0501111111", kept=False)
    b = _add(admin_client, tenant, name="B", number="0502222222", kept=False)
    other = make_tenant(db, "Other", "other")
    foreign = Contact(tenant_id=other.id, name="F", number="+971503333333")
    db.add(foreign)
    db.commit()
    r = admin_client.post(_url(tenant, "/keep"), json={"ids": [a["id"], b["id"], foreign.id], "kept": True}, headers=H)
    assert r.json() == {"updated": 2}
    assert [e.details for e in _audit(db, "contact.kept")] == [{"count": 2, "kept": True}]
    db.expire_all()
    assert db.get(Contact, a["id"]).kept and db.get(Contact, b["id"]).kept and not db.get(Contact, foreign.id).kept


@pytest.mark.parametrize("ids", [[], list(range(501))])
def test_keep_takes_one_to_five_hundred_ids(admin_client, tenant, ids):
    assert admin_client.post(_url(tenant, "/keep"), json={"ids": ids, "kept": True}, headers=H).status_code == 422


def test_an_edit_logs_which_details_changed_but_never_their_values(db, admin_client, tenant):
    c = _add(admin_client, tenant, **JOHANN)
    put = {**JOHANN, "email": "j@new-mail.de", "notes": "Call after 3"}
    assert admin_client.put(_url(tenant, f"/{c['id']}"), json=put, headers=H).status_code == 200
    d = _audit(db, "contact.updated")[-1].details
    assert d["changed"] == ["email", "notes"] and "kept" not in d
    text = json.dumps(d)
    assert "johann@weber.de" not in text and "j@new-mail.de" not in text and "Call after 3" not in text


def test_merging_keeps_the_details_and_labels(db, admin_client, tenant):
    keep = _add(admin_client, tenant, name="Johann", number="0501111111", kept=False)
    gone = _add(admin_client, tenant, name="Johann W", number="0502222222", company="Weber GmbH", say_as="Yohann",
                other_numbers=[{"number": "042222222", "label": "office"}])
    r = admin_client.post(_url(tenant, f"/{keep['id']}/merge"), json={"other_id": gone["id"]}, headers=H)
    assert r.status_code == 200
    merged = r.json()
    assert (merged["company"], merged["say_as"], merged["kept"]) == ("Weber GmbH", "Yohann", True)
    assert {"number": "+97142222222", "label": "office"} in merged["other_numbers"]
    assert {"number": "+971502222222", "label": "other"} in merged["other_numbers"]


def test_a_manager_without_contact_editing_cannot_keep(db, app, tenant):
    manager = make_member(db, tenant, "manager@test.com", MemberRole.manager)
    client = authenticate(TestClient(app), manager)
    assert client.post(_url(tenant, "/keep"), json={"ids": [1], "kept": True}, headers=H).status_code == 403
