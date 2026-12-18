"""Uploading departments from a CSV or Excel file: preview, apply, template and current list."""
import csv
import io

from openpyxl import load_workbook
from sqlalchemy import select

from backend.models import AuditEvent
from backend.routers.imports import normalise_department
from backend.services.imports.files import write_table

H = {"X-CSRF-Token": "test-csrf-token"}
HEADER = "Name,Extension,Transfer\n"
OLD_HEADER = "Name,Extension,Transfer,Notes email\n"  # before #74


def url(tenant, rest):
    return f"/api/tenants/{tenant.id}/imports/departments/{rest}"


def post(client, tenant, rest, body, name="departments.csv", **data):
    return client.post(url(tenant, rest), headers=H, files={"file": (name, body.encode(), "text/csv")}, data=data)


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


def test_normalise_department():
    assert normalise_department("Front Desk") == "front_desk"
    assert normalise_department("  Sales-Team ") == "sales_team"
    assert normalise_department("1st") is None
    assert normalise_department("") is None
    assert normalise_department("x" * 51) is None


def test_preview_marks_each_status_with_its_reason(owner_client, tenant):
    result = preview(owner_client, tenant, "\n".join([
        "Front Desk,1003,,",          # new
        "support,1999,,",             # update (extension differs)
        "billing,1001,,",             # no change
        "1st,1004,,",                 # bad name
        "Sales,12ab,,",               # bad extension
        "Sales,1005,hot,",            # bad transfer
        "front_desk,1006,,",          # second front desk
    ]) + "\n")
    assert statuses(result) == [
        ("new", None), ("update", None), ("same", None),
        ("error", "Department names start with a letter and use letters, numbers and spaces, up to 50 characters."),
        ("error", "Extensions are digits only."),
        ("error", "Transfer is warm or cold."),
        ("error", "Appears twice in this file."),
    ]
    assert result["counts"] == {"new": 1, "update": 1, "same": 1, "error": 4}
    assert result["over_limit"] == 0
    assert result["notice"] is None
    assert [r["line"] for r in result["rows"]] == [2, 3, 4, 5, 6, 7, 8]


def test_duplicate_second_row_is_the_error(owner_client, tenant):
    result = preview(owner_client, tenant, "support,1999,,\nSupport,1998,,\nSales,1,,\nsales,2,,\n")
    assert statuses(result) == [("update", None), ("error", "Appears twice in this file."),
                                ("new", None), ("error", "Appears twice in this file.")]


def test_preview_stores_nothing(owner_client, tenant, db):
    preview(owner_client, tenant, "Front Desk,1003,,\n")
    assert reload(db, tenant).department_extensions == {"billing": "1001", "support": "1002"}


def test_new_name_is_stored_normalised(owner_client, tenant, db):
    resp = post(owner_client, tenant, "apply", HEADER + "Front Desk,1003,,\n", mode="add")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"added": 1, "updated": 0, "skipped": 0, "errors": [], "notice": None}
    assert reload(db, tenant).department_extensions["front_desk"] == "1003"


def test_add_leaves_existing_departments_alone(owner_client, tenant, db):
    resp = post(owner_client, tenant, "apply", HEADER + "support,1999,,\nSales,1003,,\n", mode="add")
    assert resp.json() == {"added": 1, "updated": 0, "skipped": 1, "errors": [], "notice": None}
    assert reload(db, tenant).department_extensions == {"billing": "1001", "support": "1002", "sales": "1003"}


def test_add_and_update_changes_them(owner_client, tenant, db):
    resp = post(owner_client, tenant, "apply", HEADER + "support,1999,,\nSales,1003,,\n", mode="add_update")
    assert resp.json() == {"added": 1, "updated": 1, "skipped": 0, "errors": [], "notice": None}
    assert reload(db, tenant).department_extensions == {"billing": "1001", "support": "1999", "sales": "1003"}


def test_errors_are_skipped_and_listed(owner_client, tenant, db):
    resp = post(owner_client, tenant, "apply", HEADER + "Sales,1003,,\n9bad,1,,\nOps,x,,\n", mode="add_update")
    body = resp.json()
    assert (body["added"], body["updated"], body["skipped"]) == (1, 0, 2)
    assert body["errors"] == [
        {"line": 3, "reason": "Department names start with a letter and use letters, numbers and spaces, up to 50 characters."},
        {"line": 4, "reason": "Extensions are digits only."},
    ]


def test_blank_transfer_keeps_the_existing_one(owner_client, tenant, db):
    """An unsorted notes address from before #74 is kept too: an upload never drops it."""
    tenant.department_options = {"support": {"transfer": "cold", "notes_email": "s@acme.example.com",
                                             "send_notes": "always"}}
    db.commit()
    post(owner_client, tenant, "apply", HEADER + "support,1999,,\n", mode="add_update")
    option = reload(db, tenant).department_options["support"]
    assert option == {"transfer": "cold", "notes_email": "s@acme.example.com", "send_notes": "always"}
    assert tenant.department_extensions["support"] == "1999"


def test_transfer_is_saved(owner_client, tenant, db):
    post(owner_client, tenant, "apply", HEADER + "Sales,1003,Cold\nsupport,1002,cold\n", mode="add_update")
    reload(db, tenant)
    assert tenant.department_options["sales"] == {"transfer": "cold"}
    assert tenant.department_options["support"]["transfer"] == "cold"


def test_an_older_file_with_notes_emails_still_imports_and_says_they_are_ignored(owner_client, tenant, db):
    body = OLD_HEADER + "Sales,1003,cold,notes@acme.example.com\nOps,1004,,not an address\n"
    resp = post(owner_client, tenant, "preview", body)
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["counts"]["new"] == 2 and result["counts"]["error"] == 0
    assert result["notice"] == ("The Notes email column isn't used any more, so it was ignored. Call notes are set "
                                "for each person in the Staff directory now.")
    resp = post(owner_client, tenant, "apply", body, mode="add")
    assert resp.json()["added"] == 2 and resp.json()["notice"] == result["notice"]
    reload(db, tenant)
    assert tenant.department_options["sales"] == {"transfer": "cold"}
    assert "notes_email" not in str(tenant.department_options)
    # an older file whose column is empty needs no message
    assert preview(owner_client, tenant, "")["notice"] is None
    resp = post(owner_client, tenant, "preview", OLD_HEADER + "Sales,1003,,\n")
    assert resp.json()["notice"] is None


def test_transfer_only_difference_is_an_update(owner_client, tenant):
    tenant_rows = preview(owner_client, tenant, "support,1002,cold,\nsupport2,1,,\n")["rows"]
    assert tenant_rows[0]["status"] == "update"


def test_options_problem_is_an_error(owner_client, tenant, db):
    """Someone in the department set to be asked about notes: it can't turn cold, where nobody is asked (#74)."""
    tenant.staff_directory = [{"name": "Sam", "extension": "201", "department": "support",
                               "email": "sam@acme.example.com", "send_notes": "ask"}]
    db.commit()
    result = preview(owner_client, tenant, "support,1002,cold,\n")
    assert statuses(result) == [("error", "Sam can't be asked about notes: support puts calls straight through, so "
                                          "nobody is asked. Choose Always or Never.")]


def test_fifty_department_limit(owner_client, tenant, db):
    tenant.department_extensions = {f"d{i}": "1" for i in range(49)}
    db.commit()
    result = preview(owner_client, tenant, "Extra one,2,,\nExtra two,3,,\nd1,9,,\n")
    assert statuses(result) == [("new", None), ("error", "Over the 50-department limit."), ("update", None)]
    assert result["over_limit"] == 1
    resp = post(owner_client, tenant, "apply", HEADER + "Extra one,2,,\nExtra two,3,,\n", mode="add")
    assert resp.json()["added"] == 1
    assert len(reload(db, tenant).department_extensions) == 50


def test_apply_audits_with_the_file_and_counts(owner_client, tenant, db):
    post(owner_client, tenant, "apply", HEADER + "support,1999,,\nSales,1003,,\nbad name!,1,,\n",
         name="my list.csv", mode="add")
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "import.departments"))
    assert event.tenant_id == tenant.id
    assert event.details == {"file": "my list.csv", "mode": "add", "added": 1, "updated": 0, "skipped": 2}


def test_apply_uses_the_file_it_is_sent(owner_client, tenant, db):
    assert preview(owner_client, tenant, "Alpha,1,,\n")["counts"]["new"] == 1
    post(owner_client, tenant, "apply", HEADER + "Beta,2,,\n", mode="add")
    extensions = reload(db, tenant).department_extensions
    assert "beta" in extensions and "alpha" not in extensions


def test_excel_files_work(owner_client, tenant):
    data = write_table(["Name", "Extension", "Transfer"], [["Front Desk", "1003", ""]], "xlsx")
    resp = owner_client.post(url(tenant, "preview"), headers=H, files={"file": ("d.xlsx", data, "application/octet-stream")})
    assert resp.status_code == 200
    assert resp.json()["counts"]["new"] == 1


def test_unreadable_and_missing_column_files_are_422(owner_client, tenant):
    resp = post(owner_client, tenant, "preview", "Name\nSales\n")
    assert resp.status_code == 422
    assert resp.json()["detail"] == "The file has no Extension column."
    resp = post(owner_client, tenant, "preview", "x", name="d.txt")
    assert resp.status_code == 422


def test_oversize_file_is_413(owner_client, tenant):
    resp = post(owner_client, tenant, "preview", HEADER + "a" * 1_048_577)
    assert resp.status_code == 413


def test_apply_needs_a_valid_mode(owner_client, tenant):
    assert post(owner_client, tenant, "apply", HEADER, mode="remove").status_code == 422
    assert owner_client.post(url(tenant, "apply"), headers=H,
                             files={"file": ("d.csv", HEADER.encode(), "text/csv")}).status_code == 422


def test_template_has_only_the_header(owner_client, tenant):
    resp = owner_client.get(url(tenant, "template"))
    assert resp.status_code == 200
    assert resp.headers["content-disposition"] == 'attachment; filename="departments.csv"'
    assert list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")))) == [["Name", "Extension", "Transfer"]]
    resp = owner_client.get(url(tenant, "template") + "?format=xlsx")
    assert resp.headers["content-disposition"] == 'attachment; filename="departments.xlsx"'
    sheet = load_workbook(io.BytesIO(resp.content)).worksheets[0]
    assert [[c.value for c in r] for r in sheet.iter_rows()] == [["Name", "Extension", "Transfer"]]


def test_current_list_holds_todays_departments(owner_client, tenant, db):
    tenant.department_options = {"support": {"transfer": "cold", "notes_email": "s@acme.example.com",
                                             "send_notes": "never"}}
    db.commit()
    resp = owner_client.get(url(tenant, "current"))
    assert list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")))) == [
        ["Name", "Extension", "Transfer"], ["billing", "1001", "warm"], ["support", "1002", "cold"]]
    resp = owner_client.get(url(tenant, "current") + "?format=xlsx")
    sheet = load_workbook(io.BytesIO(resp.content)).worksheets[0]
    assert [c.value for c in next(sheet.iter_rows(min_row=2, max_row=2))] == ["billing", "1001", "warm"]


def test_current_list_uploads_back_as_no_change(owner_client, tenant):
    body = owner_client.get(url(tenant, "current")).content
    resp = owner_client.post(url(tenant, "preview"), headers=H, files={"file": ("departments.csv", body, "text/csv")})
    assert resp.json()["counts"] == {"new": 0, "update": 0, "same": 2, "error": 0}


def test_manager_can_upload(manager_client, tenant):
    assert post(manager_client, tenant, "preview", HEADER + "Sales,1,,\n").status_code == 200




def test_new_department_starts_from_the_defaults_not_leftover_options(owner_client, tenant, db):
    tenant.department_options = {"sales": {"transfer": "cold", "notes_email": "old@acme.example.com",
                                           "send_notes": "always"}}
    db.commit()
    post(owner_client, tenant, "apply", HEADER + "Sales,1003,,\n", mode="add")
    reload(db, tenant)
    assert tenant.department_extensions["sales"] == "1003"
    assert tenant.department_options["sales"] == {"transfer": "warm"}


def test_a_body_well_over_the_limit_is_refused_before_it_is_read(owner_client, tenant):
    """BodyLimit covers the import routes: the declared length decides, before CSRF, auth or the form."""
    from backend.routers import imports

    big = (HEADER + "a" * (imports.MAX_BODY + 1)).encode()
    resp = owner_client.post(url(tenant, "apply"), files={"file": ("d.csv", big, "text/csv")}, data={"mode": "add"})
    assert resp.status_code == 413  # without the middleware this is CSRF's 403: no token was sent
    assert resp.json() == {"detail": "The file is over 1 MB."}
    small = owner_client.post(url(tenant, "apply"), files={"file": ("d.csv", HEADER.encode(), "text/csv")},
                              data={"mode": "add"})
    assert small.status_code == 403  # the same request under the limit reaches CSRF
    # A file just over 1 MB still reaches the route's own check, with the same message.
    resp = post(owner_client, tenant, "preview", HEADER + "a" * 1_048_577)
    assert (resp.status_code, resp.json()["detail"]) == (413, "The file is over 1 MB.")
