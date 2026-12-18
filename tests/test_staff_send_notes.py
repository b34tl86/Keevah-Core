"""Send notes on each person in the staff directory (#74): saved and checked, audited, told to telephony, and the
department notes addresses from before it moved to the people they belong to."""
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, SystemSetting
from backend.services import transfer_notes

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
JOHN = {"name": "John Smith", "extension": "201", "department": "billing", "email": "john@acme.example.com"}
SAM = {"name": "Sam Lee", "extension": "202", "department": "support", "email": None}


def save(client, tenant, **body):
    return client.put(f"/api/tenants/{tenant.id}", json=body, headers=H)


def events(db, action="staff.send_notes_changed"):
    db.expire_all()
    return [e.details for e in db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id))]


def test_send_notes_is_saved_and_returned(admin_client, tenant):
    resp = save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "ask"}, SAM])
    assert resp.status_code == 200, resp.json()
    assert [p["send_notes"] for p in resp.json()["staff_directory"]] == ["ask", "never"]


def test_always_and_ask_need_an_email(admin_client, tenant):
    for choice in ("always", "ask"):
        resp = save(admin_client, tenant, staff_directory=[{**SAM, "send_notes": choice}])
        assert resp.status_code == 422
        assert resp.json()["detail"] == "Add an email for Sam Lee before sending them call notes."


def test_ask_is_not_available_on_a_cold_department(admin_client, db, tenant):
    tenant.department_options = {"billing": {"transfer": "cold"}}
    db.commit()
    resp = save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "ask"}])
    assert resp.status_code == 422
    assert "Choose Always or Never" in resp.json()["detail"]
    # nor can a department turn cold while someone in it is set to ask
    tenant.department_options = {}
    db.commit()
    assert save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "ask"}]).status_code == 200
    resp = save(admin_client, tenant, department_options={"billing": {"transfer": "cold"}})
    assert resp.status_code == 422 and "John Smith can't be asked" in resp.json()["detail"]


def test_changes_are_audited_by_person(admin_client, db, tenant):
    save(admin_client, tenant, staff_directory=[JOHN, SAM])
    assert events(db) == []  # never, as before
    save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "always"}, SAM])
    save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "ask"}, SAM])
    assert events(db) == [{"person": "John Smith", "from": "never", "to": "always"},
                          {"person": "John Smith", "from": "always", "to": "ask"}]


def test_a_saved_list_without_send_notes_is_no_change(admin_client, db, tenant):
    """Saved before #74: no Send notes on anyone. The form sends "never" back: not a change."""
    tenant.staff_directory = [JOHN]
    db.commit()
    resp = save(admin_client, tenant, staff_directory=[{**JOHN, "send_notes": "never"}])
    assert resp.status_code == 200
    assert events(db, "tenant.updated") == []


def test_telephony_is_told_each_persons_send_notes_but_never_an_address(client, db, tenant):
    tenant.staff_directory = [{**JOHN, "send_notes": "ask"}, SAM]
    db.commit()
    resp = client.get(f"/internal/config/{tenant.id}", headers=SECRET)
    assert [(p["name"], p["send_notes"]) for p in resp.json()["staff_directory"]] == [
        ("John Smith", "ask"), ("Sam Lee", "never")]
    assert resp.json()["department_options"]["billing"] == {
        "transfer": "warm", "ring": "department", "send_notes": "ask", "ask_notes": True}
    assert "acme.example.com" not in resp.text


# ------------------------------------------------------------ department addresses from before #74


OLD = {"transfer": "warm", "notes_email": "John@Acme.example.com", "send_notes": "always"}
UNMATCHED = {"transfer": "warm", "notes_email": "support-team@acme.example.com", "send_notes": "ask"}


def test_the_upgrade_moves_each_address_to_its_person(db, tenant):
    tenant.department_options = {"billing": OLD, "support": UNMATCHED}
    tenant.staff_directory = [JOHN, SAM]
    db.commit()
    transfer_notes.backfill(db)
    db.refresh(tenant)
    assert tenant.department_options == {"billing": {"transfer": "warm"}, "support": UNMATCHED}
    assert [p.get("send_notes", "never") for p in tenant.staff_directory] == ["always", "never"]
    assert events(db) == [{"person": "John Smith", "send_notes": "always",
                           "note": "upgrade: moved from the billing department"}]
    assert db.get(SystemSetting, transfer_notes.FLAG) is not None
    transfer_notes.backfill(db)  # once only
    assert len(events(db)) == 1


def test_a_persons_own_choice_wins_and_a_cold_ask_moves_as_always(db, tenant):
    tenant.department_options = {"billing": {**OLD, "transfer": "cold", "send_notes": "ask"}}
    tenant.staff_directory = [JOHN]
    transfer_notes.adopt(tenant)
    assert tenant.staff_directory[0]["send_notes"] == "always" and tenant.department_options["billing"] == {
        "transfer": "cold"}
    tenant.department_options = {"billing": {**OLD, "send_notes": "always"}}
    tenant.staff_directory = [{**JOHN, "send_notes": "ask"}]
    transfer_notes.adopt(tenant)
    assert tenant.staff_directory[0]["send_notes"] == "ask"


def test_admins_see_the_addresses_to_sort_out(admin_client, viewer_client, db, tenant):
    tenant.department_options = {"support": UNMATCHED}
    db.commit()
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert body["notes_to_sort"] == [{"department": "support", "email": "support-team@acme.example.com",
                                      "send_notes": "ask"}]
    assert body["department_options"] == {"support": {"transfer": "warm", "ring": "department"}}


def test_saving_departments_keeps_an_unsorted_address(admin_client, db, tenant):
    tenant.department_options = {"support": UNMATCHED}
    db.commit()
    resp = save(admin_client, tenant, department_options={"support": {"transfer": "warm", "ring": "fallback"}})
    assert resp.status_code == 200, resp.json()
    db.refresh(tenant)
    assert tenant.department_options["support"] == {**UNMATCHED, "ring": "fallback"}


def test_giving_someone_the_address_moves_it_to_them(admin_client, db, tenant):
    tenant.department_options = {"support": UNMATCHED}
    db.commit()
    resp = save(admin_client, tenant, staff_directory=[{**SAM, "email": "support-team@acme.example.com"}])
    assert resp.status_code == 200, resp.json()
    assert resp.json()["notes_to_sort"] == []
    assert resp.json()["staff_directory"][0]["send_notes"] == "ask"
    assert events(db) == [{"person": "Sam Lee", "from": "never", "to": "ask",
                           "note": "moved from the support department"}]


def test_an_admin_can_stop_an_unsorted_address(admin_client, viewer_client, db, tenant):
    tenant.department_options = {"support": UNMATCHED}
    db.commit()
    assert save(viewer_client, tenant, stop_department_notes=["support"]).status_code == 403
    resp = save(admin_client, tenant, stop_department_notes=["support"])
    assert resp.status_code == 200, resp.json()
    assert resp.json()["notes_to_sort"] == []
    db.refresh(tenant)
    assert tenant.department_options == {"support": {"transfer": "warm"}}
    assert events(db, "department.notes_stopped") == [{"department": "support"}]


def test_a_person_on_never_in_an_unsorted_department_is_still_asked_its_way(client, db, tenant):
    """Until it's sorted out, a named person whose own Send notes is Never takes the department's old setting, so
    nothing that used to be sent stops."""
    tenant.department_options = {"support": UNMATCHED}
    tenant.staff_directory = [SAM]
    db.commit()
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert body["staff_directory"][0]["send_notes"] == "ask"
    assert body["department_options"]["support"]["send_notes"] == "ask"
    assert "support-team" not in str(body)
