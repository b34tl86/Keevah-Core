"""Contacts as a CSV file (#68): export, and import with every row checked like the API checks it."""
import csv
import io
from unittest.mock import ANY

from backend.models import AuditEvent, Contact
from tests.conftest import make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
COLUMNS = ["name", "number", "company", "email", "job_title", "notes", "say_as", "kept", "mobile", "office", "home",
           "other"]
JOHANN = {"name": "Johann Weber", "number": "0501111111", "company": "Weber GmbH", "email": "johann@weber.de",
          "job_title": "Buyer", "notes": "Prefers, morning\ncalls", "say_as": "Yohann",
          "other_numbers": [{"number": "042222222", "label": "office"}, {"number": "043333333", "label": "office"},
                            {"number": "0504444444", "label": "mobile"}, {"number": "042555555", "label": "other"}]}
SARA = {"name": "Sara Khan", "number": "0507654321", "kept": False}


def _url(tenant, tail=""):
    return f"/api/tenants/{tenant.id}/contacts{tail}"


def _add(client, tenant, **body):
    r = client.post(_url(tenant), json=body, headers=H)
    assert r.status_code == 201, r.text


def _import(client, tenant, text, name="contacts.csv"):
    data = text if isinstance(text, bytes) else text.encode()
    return client.post(_url(tenant, "/import"), files={"file": (name, data, "text/csv")}, headers=H)


def _all(db):
    db.expire_all()
    return sorted((c.name, c.number, c.company, c.email, c.job_title, c.notes, c.say_as, c.kept,
                   sorted(c.other_numbers or []), sorted((c.number_labels or {}).items()))
                  for c in db.query(Contact))


def _audit(db, action):
    db.expire_all()
    return [e for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action == action]


def _csv(*rows, header=COLUMNS):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def test_export_lists_every_field_with_numbers_grouped_by_label(admin_client, tenant):
    _add(admin_client, tenant, **JOHANN)
    r = admin_client.get(_url(tenant, "/export"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="contacts.csv"' in r.headers["content-disposition"]
    assert r.content.startswith(b"\xef\xbb\xbf")  # a byte-order mark, for Excel
    rows = list(csv.DictReader(io.StringIO(r.text.removeprefix("\ufeff"))))
    assert list(rows[0]) == COLUMNS
    assert rows[0] == {"name": "Johann Weber", "number": "'+971501111111", "company": "Weber GmbH",
                       "email": "johann@weber.de", "job_title": "Buyer", "notes": "Prefers, morning\ncalls",
                       "say_as": "Yohann", "kept": "yes", "mobile": "'+971504444444",
                       "office": "'+97142222222; +97143333333", "home": "", "other": "'+97142555555"}


def test_export_then_import_round_trips_every_field(db, admin_client, tenant):
    _add(admin_client, tenant, **JOHANN)
    _add(admin_client, tenant, **SARA)
    before = _all(db)
    csv_text = admin_client.get(_url(tenant, "/export")).text
    db.query(Contact).delete()
    db.commit()
    r = _import(admin_client, tenant, csv_text)
    assert r.status_code == 200 and r.json() == {"added": 2, "updated": 0, "problems": []}
    assert _all(db) == before


def test_an_import_row_matching_an_other_number_updates_that_contact(db, admin_client, tenant):
    _add(admin_client, tenant, **JOHANN)
    r = _import(admin_client, tenant, _csv(["Johann Weber", "042222222", "New Co", "", "", "", "", "", "", "", "", ""]))
    assert r.json() == {"added": 0, "updated": 1, "problems": []}
    johann = db.query(Contact).one()
    assert johann.company == "New Co" and johann.number == "+971501111111"
    assert (johann.email, johann.say_as, johann.kept) == ("johann@weber.de", "Yohann", True)  # empty cells change nothing
    assert len(johann.other_numbers) == 4


def test_an_import_adds_a_contact_that_is_kept_unless_the_file_says_no(db, admin_client, tenant):
    r = _import(admin_client, tenant, "name,number,kept\nAnn,0501111111,\nBob,0502222222,no\nCy,0503333333,yes\n")
    assert r.json() == {"added": 3, "updated": 0, "problems": []}
    assert {c.name: c.kept for c in db.query(Contact)} == {"Ann": True, "Bob": False, "Cy": True}


def test_bad_rows_are_reported_and_good_rows_still_saved(db, admin_client, tenant):
    r = _import(admin_client, tenant, _csv(["Ann", "0501111111", "", "", "", "", "", "", "", "", "", ""],
                                           ["Bob", "0502222222", "", "x", "", "", "", "", "", "", "", ""],
                                           ["Cy", "123", "", "", "", "", "", "", "", "", "", ""]))
    body = r.json()
    assert body["added"] == 1 and body["updated"] == 0
    assert body["problems"] == [{"row": 3, "field": "email", "message": ANY},
                                {"row": 4, "field": "number", "message": ANY}]
    assert [c.name for c in db.query(Contact)] == ["Ann"]


def test_a_repeated_number_in_the_file_updates_the_contact_the_first_row_added(db, admin_client, tenant):
    r = _import(admin_client, tenant, "name,number\nAnn,0501111111\nBob,0501111111\n")
    body = r.json()
    assert body["added"] == 1 and body["updated"] == 1  # the second row is the same number: it updates Ann
    assert db.query(Contact).one().name == "Bob"


def test_other_numbers_come_from_the_label_columns(db, admin_client, tenant):
    r = _import(admin_client, tenant, "name,number,mobile,office\nAnn,0501111111,0502222222; 0503333333,042222222\n")
    assert r.json()["added"] == 1
    ann = db.query(Contact).one()
    assert ann.other_numbers == ["+971502222222", "+971503333333", "+97142222222"]
    assert ann.number_labels == {"+971502222222": "mobile", "+971503333333": "mobile", "+97142222222": "office"}


def test_a_bad_other_number_is_reported_and_the_row_not_saved(db, admin_client, tenant):
    r = _import(admin_client, tenant, "name,number,office\nAnn,0501111111,12\n")
    body = r.json()
    assert body["added"] == 0 and body["problems"][0]["row"] == 2 and body["problems"][0]["field"].startswith("other")
    assert db.query(Contact).count() == 0


def test_a_file_that_isnt_a_contacts_csv_is_refused(db, admin_client, tenant):
    many = "name,number\n" + "".join(f"P{i},050{i:07d}\n" for i in range(1001))
    for bad in ("name,number\nJosé,0501111111\n".encode("latin-1"), b"company,email\nX,y@z.com\n",
                b"name,company\nX,Y\n", b"x" * (1024 * 1024 + 1024), many.encode()):
        r = _import(admin_client, tenant, bad)
        assert r.status_code == 422 and r.json()["detail"][0]["loc"][-1] == "file", bad[:30]
    assert db.query(Contact).count() == 0


def test_a_spreadsheets_byte_order_mark_and_header_case_are_fine(db, admin_client, tenant):
    r = _import(admin_client, tenant, "﻿Name,Number\r\nAnn,0501111111\r\n".encode())
    assert r.json()["added"] == 1


def test_a_formula_in_a_text_field_is_exported_as_text(admin_client, tenant):
    _add(admin_client, tenant, name="Ann", number="0501111111", notes="=HYPERLINK(\"http://x\")")
    text = admin_client.get(_url(tenant, "/export")).text
    assert "'=HYPERLINK" in text
    r = _import(admin_client, tenant, text.replace("Ann,", "Bea,").replace("'+971501111111", "0502222222"))
    assert r.json()["added"] == 1


def test_import_stops_at_the_contact_limit(db, admin_client, tenant, monkeypatch):
    from backend.services import contacts
    monkeypatch.setattr(contacts, "MAX_CONTACTS", 1)
    r = _import(admin_client, tenant, "name,number\nAnn,0501111111\nBob,0502222222\n")
    body = r.json()
    assert body["added"] == 1 and body["problems"] == [{"row": 3, "field": "number", "message": contacts.TOO_MANY}]


def test_export_and_import_are_in_the_audit_log(db, admin_client, tenant):
    _add(admin_client, tenant, **SARA)
    admin_client.get(_url(tenant, "/export"))
    _import(admin_client, tenant, "name,number\nAnn,0501111111\nBob,x\n")
    assert _audit(db, "contacts.exported")[0].details == {"rows": 1}
    assert _audit(db, "contacts.imported")[0].details == {"added": 1, "updated": 0, "problems": 1}


def test_another_organisations_contacts_are_not_exported(db, admin_client, tenant):
    other = make_tenant(db, name="Other", subdomain="other")
    db.add(Contact(tenant_id=other.id, name="Secret", number="+971509999999", source="admin"))
    db.commit()
    assert "Secret" not in admin_client.get(_url(tenant, "/export")).text


def test_a_file_far_over_1_mb_is_refused_before_it_is_read(db, admin_client, tenant):
    r = _import(admin_client, tenant, b"x" * (2 * 1024 * 1024))
    assert r.status_code == 413 and r.json()["detail"] == "The file is over 1 MB."


def test_exported_numbers_are_text_so_a_spreadsheet_keeps_the_plus(admin_client, tenant):
    _add(admin_client, tenant, **JOHANN)
    rows = list(csv.reader(io.StringIO(admin_client.get(_url(tenant, "/export")).text.lstrip("\ufeff"))))
    row = dict(zip(rows[0], rows[1]))
    assert row["number"] == "'+971501111111"
    assert row["office"].startswith("'+971") and row["mobile"].startswith("'+971")


def _five_numbers(db, tenant):
    c = Contact(tenant_id=tenant.id, name="Merged", number="+971501111111", source="admin", kept=True,
                other_numbers=[f"+97150222222{i}" for i in range(5)],
                number_labels={f"+97150222222{i}": "mobile" for i in range(5)})
    db.add(c)
    db.commit()
    return c


def test_a_merged_contact_with_five_other_numbers_can_still_be_renamed(db, admin_client, tenant):
    c = _five_numbers(db, tenant)
    body = {"name": "Renamed", "number": "0501111111",
            "other_numbers": [{"number": f"+97150222222{i}", "label": "mobile"} for i in range(5)]}
    r = admin_client.put(_url(tenant, f"/{c.id}"), json=body, headers=H)
    assert r.status_code == 200 and len(r.json()["other_numbers"]) == 5
    body["other_numbers"].append({"number": "0503333333", "label": "home"})
    assert admin_client.put(_url(tenant, f"/{c.id}"), json=body, headers=H).status_code == 422


def test_an_import_row_can_update_a_contact_that_has_five_other_numbers(db, admin_client, tenant):
    _five_numbers(db, tenant)
    text = admin_client.get(_url(tenant, "/export")).text.replace("Merged", "Renamed")
    r = _import(admin_client, tenant, text)
    assert r.json() == {"added": 0, "updated": 1, "problems": []}
    db.expire_all()
    assert db.query(Contact).one().name == "Renamed"
