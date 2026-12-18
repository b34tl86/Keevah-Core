"""Uploading the staff directory from a CSV or Excel file: preview, apply, template and current list."""
import csv
import io

from openpyxl import load_workbook
from sqlalchemy import select

from backend.models import AuditEvent
from backend.services import staff_pins
from backend.services.imports.files import write_table

H = {"X-CSRF-Token": "test-csrf-token"}
HEADER = "Name,Extension,Department,Email\n"
COLUMNS = ["Name", "Extension", "Department", "Email", "Send notes"]  # HEADER: a file from before #74 still reads


def url(tenant, rest):
    return f"/api/tenants/{tenant.id}/imports/staff/{rest}"


def post(client, tenant, rest, body, name="staff.csv", **data):
    if isinstance(body, str):
        body = body.encode("utf-8")
    return client.post(url(tenant, rest), headers=H, files={"file": (name, body, "text/csv")}, data=data)


def preview(client, tenant, body):
    resp = post(client, tenant, "preview", HEADER + body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def statuses(result):
    return [(r["status"], r["reason"]) for r in result["rows"]]


def reload(db, tenant):
    db.expire_all()
    db.refresh(tenant)
    return tenant


def people(db, tenant, *entries):
    tenant.staff_directory = [{"name": n, "extension": x, "department": d, "email": e} for n, x, d, e in entries]
    db.commit()


def test_preview_marks_each_status_with_its_reason(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", "billing", "sam@acme.example.com"),
           ("Dana Fox", "202", None, "dana@acme.example.com"))
    result = preview(owner_client, tenant, "\n".join([
        "Ola Berg,301,Billing,ola@acme.example.com",    # new
        "sam  LEE,250,,",                                # update (extension differs)
        "Dana Fox,202,,",                                # no change (blank cells keep what is stored)
        "1st Person,1,,",                                # bad name
        "Pat Kay,12ab,,",                                # bad extension
        "Pat Kay,300,Nowhere,",                          # bad department
        "Pat Kay,300,,nope",                             # bad email
        "Ola berg,302,,",                                # second Ola
        "Ivy Roe,303,,SAM@acme.example.com",             # Sam's email
        "Max Fry,304,,ola@acme.example.com",             # Ola's email, from the file
    ]) + "\n")
    assert statuses(result) == [
        ("new", None), ("update", None), ("same", None),
        ("error", "Names start with a letter and use letters, spaces, . ' and -, up to 50 characters."),
        ("error", "Extensions are digits only."),
        ("error", "There's no department called Nowhere."),
        ("error", "That isn't an email address."),
        ("error", "Appears twice in this file."),
        ("error", "SAM@acme.example.com is already used by Sam Lee."),
        ("error", "ola@acme.example.com is already used by Ola Berg."),
    ]
    assert result["counts"] == {"new": 1, "update": 1, "same": 1, "error": 7}
    assert result["over_limit"] == 0
    assert [r["line"] for r in result["rows"]] == list(range(2, 12))
    assert result["rows"][0]["values"] == {"Name": "Ola Berg", "Extension": "301", "Department": "Billing",
                                           "Email": "ola@acme.example.com", "Send notes": ""}


def test_preview_stores_nothing(owner_client, tenant, db):
    preview(owner_client, tenant, "Ola Berg,301,,\n")
    assert reload(db, tenant).staff_directory in (None, [])


def test_add_keeps_the_extension_and_add_update_changes_it(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", None, None))
    body = HEADER + "sam lee,250,support,sam@acme.example.com\nOla Berg,301,,\n"
    resp = post(owner_client, tenant, "apply", body, mode="add")
    assert resp.json() == {"added": 1, "updated": 0, "skipped": 1, "errors": []}
    assert reload(db, tenant).staff_directory[0] == {"name": "Sam Lee", "extension": "201", "department": None,
                                                     "email": None}
    resp = post(owner_client, tenant, "apply", body, mode="add_update")
    assert resp.json() == {"added": 0, "updated": 1, "skipped": 0, "errors": []}
    assert reload(db, tenant).staff_directory == [
        {"name": "Sam Lee", "extension": "250", "department": "support", "email": "sam@acme.example.com",
         "send_notes": "never"},
        {"name": "Ola Berg", "extension": "301", "department": None, "email": None, "send_notes": "never"}]


def test_update_keeps_the_stored_name_spelling(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", None, None))
    post(owner_client, tenant, "apply", HEADER + "SAM LEE,250,,\n", mode="add_update")
    assert reload(db, tenant).staff_directory[0]["name"] == "Sam Lee"


def test_errors_are_skipped_and_listed(owner_client, tenant, db):
    resp = post(owner_client, tenant, "apply", HEADER + "Ola Berg,301,,\n9bad,1,,\nPat Kay,x,,\n", mode="add_update")
    body = resp.json()
    assert (body["added"], body["updated"], body["skipped"]) == (1, 0, 2)
    assert body["errors"] == [
        {"line": 3, "reason": "Names start with a letter and use letters, spaces, . ' and -, up to 50 characters."},
        {"line": 4, "reason": "Extensions are digits only."}]


def test_email_used_by_another_person_is_an_error(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", None, "sam@acme.example.com"))
    result = preview(owner_client, tenant, "Ola Berg,301,,sam@acme.example.com\nSam Lee,201,,sam@acme.example.com\n")
    assert statuses(result) == [("error", "sam@acme.example.com is already used by Sam Lee."), ("same", None)]


def test_email_domain_is_lower_cased(owner_client, tenant, db):
    post(owner_client, tenant, "apply", HEADER + "Ola Berg,301,,Ola@ACME.example.com\n", mode="add")
    assert reload(db, tenant).staff_directory[0]["email"] == "Ola@acme.example.com"


def test_two_hundred_person_limit(owner_client, tenant, db):
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    existing = [(f"Person {letters[i // 26]}{letters[i % 26]}", "1", None, None) for i in range(199)]
    people(db, tenant, *existing)
    result = preview(owner_client, tenant, "New One,2,,\nNew Two,3,,\nNew Three,4,,\nPerson AA,9,,\n")
    assert statuses(result) == [("new", None), ("error", "Over the 200-person limit."),
                                ("error", "Over the 200-person limit."), ("update", None)]
    assert result["over_limit"] == 2
    resp = post(owner_client, tenant, "apply", HEADER + "New One,2,,\nNew Two,3,,\nNew Three,4,,\n", mode="add")
    assert resp.json()["added"] == 1
    assert len(reload(db, tenant).staff_directory) == 200


def test_arabic_name_and_email_round_trip(owner_client, tenant, db):
    row = ["أمل الحسن", "310", "billing", "أمل@example.com", "never"]
    bom_csv = (",".join(COLUMNS) + "\n" + ",".join(row) + "\n").encode("utf-8-sig")
    xlsx = write_table(COLUMNS, [row], "xlsx")
    for name, data in (("s.csv", bom_csv), ("s.xlsx", xlsx)):
        result = post(owner_client, tenant, "preview", data, name=name).json()
        assert result["counts"]["new"] == 1, result
        assert result["rows"][0]["values"]["Name"] == "أمل الحسن"
    assert post(owner_client, tenant, "apply", bom_csv, mode="add").json()["added"] == 1
    assert reload(db, tenant).staff_directory[0]["name"] == "أمل الحسن"
    current = owner_client.get(url(tenant, "current")).content.decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(current)))[1] == row
    sheet = load_workbook(io.BytesIO(owner_client.get(url(tenant, "current") + "?format=xlsx").content)).worksheets[0]
    assert [c.value for c in next(sheet.iter_rows(min_row=2, max_row=2))] == row
    again = post(owner_client, tenant, "preview", current.encode("utf-8-sig")).json()
    assert again["counts"] == {"new": 0, "update": 0, "same": 1, "error": 0}


def test_no_response_or_download_holds_a_pin(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", None, None))
    staff_pins.set_pin(db, tenant, "Sam Lee", "7391")
    db.commit()
    seen = [
        owner_client.get(url(tenant, "current")).content,
        owner_client.get(url(tenant, "current") + "?format=xlsx").content,
        owner_client.get(url(tenant, "template")).content,
        post(owner_client, tenant, "preview", HEADER + "Sam Lee,250,,\n").content,
        post(owner_client, tenant, "apply", HEADER + "Sam Lee,250,,\n", mode="add_update").content,
    ]
    assert not any(b"7391" in body or b"pin" in body.lower() for body in seen)
    assert staff_pins.names_with_pin(db, tenant.id) == ["Sam Lee"]


def test_apply_audits_with_the_file_and_counts(owner_client, tenant, db):
    people(db, tenant, ("Sam Lee", "201", None, None))
    post(owner_client, tenant, "apply", HEADER + "Sam Lee,250,,\nOla Berg,301,,\n9bad,1,,\n", name="my list.csv",
         mode="add")
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "import.staff"))
    assert event.tenant_id == tenant.id
    assert event.details == {"file": "my list.csv", "mode": "add", "added": 1, "updated": 0, "skipped": 2}


def test_apply_uses_the_file_it_is_sent(owner_client, tenant, db):
    assert preview(owner_client, tenant, "Alpha Ant,1,,\n")["counts"]["new"] == 1
    post(owner_client, tenant, "apply", HEADER + "Beta Bee,2,,\n", mode="add")
    assert [p["name"] for p in reload(db, tenant).staff_directory] == ["Beta Bee"]


def test_template_and_current_list(owner_client, tenant, db):
    resp = owner_client.get(url(tenant, "template"))
    assert resp.headers["content-disposition"] == 'attachment; filename="staff.csv"'
    assert list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")))) == [COLUMNS]
    people(db, tenant, ("Sam Lee", "201", "billing", "sam@acme.example.com"), ("Dana Fox", "202", None, None))
    resp = owner_client.get(url(tenant, "current"))
    assert list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")))) == [
        COLUMNS, ["Sam Lee", "201", "billing", "sam@acme.example.com", "never"], ["Dana Fox", "202", "", "", "never"]]
    again = owner_client.post(url(tenant, "preview"), headers=H, files={"file": ("staff.csv", resp.content, "text/csv")})
    assert again.json()["counts"] == {"new": 0, "update": 0, "same": 2, "error": 0}


def test_missing_column_and_bad_mode(owner_client, tenant):
    resp = post(owner_client, tenant, "preview", "Name\nSam\n")
    assert resp.status_code == 422 and resp.json()["detail"] == "The file has no Extension column."
    assert post(owner_client, tenant, "apply", HEADER, mode="remove").status_code == 422


def test_manager_can_upload(manager_client, tenant):
    assert post(manager_client, tenant, "preview", HEADER + "Ola Berg,1,,\n").status_code == 200


def test_send_notes_imports_and_exports(owner_client, tenant, db):
    """#74: Send notes is a column. Blank keeps what is saved (never for someone new); Always and Ask need an email;
    Ask can't be on a cold department. A change is in the audit log with the person's name."""
    tenant.department_options = {"support": {"transfer": "cold"}}
    people(db, tenant, ("Sam Lee", "201", "billing", "sam@acme.example.com"))
    header = ",".join(COLUMNS) + "\n"
    result = post(owner_client, tenant, "preview", header + "\n".join([
        "Sam Lee,201,billing,,Always",                     # update: blank email keeps Sam's
        "Ola Berg,301,,ola@acme.example.com,ask",          # new
        "Max Fry,302,,,always",                            # no email
        "Ivy Roe,303,support,ivy@acme.example.com,ask",    # cold department
        "Dee Kay,304,,,sometimes",                         # not a choice
        "Lou Ash,305,,,",                                  # blank: never
    ]) + "\n").json()
    assert statuses(result) == [
        ("update", None), ("new", None),
        ("error", "Add an email for Max Fry before sending them call notes."),
        ("error", "Ivy Roe can't be asked about notes: support puts calls straight through, so nobody is asked. "
                  "Choose Always or Never."),
        ("error", "Send notes is never, always or ask."),
        ("new", None)]
    post(owner_client, tenant, "apply", header + "Sam Lee,201,billing,,Always\nOla Berg,301,,ola@acme.example.com,ask\n"
         "Lou Ash,305,,,\n", mode="add_update")
    staff = {p["name"]: p["send_notes"] for p in reload(db, tenant).staff_directory}
    assert staff == {"Sam Lee": "always", "Ola Berg": "ask", "Lou Ash": "never"}
    events = db.scalars(select(AuditEvent).where(AuditEvent.action == "staff.send_notes_changed")).all()
    assert sorted((e.details["person"], e.details["from"], e.details["to"]) for e in events) == [
        ("Ola Berg", "never", "ask"), ("Sam Lee", "never", "always")]
    current = owner_client.get(url(tenant, "current")).content.decode("utf-8-sig")
    assert list(csv.reader(io.StringIO(current)))[1] == ["Sam Lee", "201", "billing", "sam@acme.example.com", "always"]
