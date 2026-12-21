"""A call's email history: who each email was for, and whether the address they have now is still the one used (#71)."""
from backend.database import utcnow
from backend.models import AuditEvent, MemberRole
from backend.services import deliveries
from backend.services.email_service import deliver_call_summary
from tests.conftest import make_call_log, make_member
from tests.test_email_service import H, outbox, save_server  # noqa: F401 (fixtures)


def _history(client, call):
    response = client.get(f"/api/call-logs/{call.id}/deliveries")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_the_history_shows_each_recipient_and_flags_a_changed_address(
        db, tenant, super_admin, admin_client, admin, outbox):
    save_server(db, super_admin)
    sara = make_member(db, tenant, "sara@old.example", MemberRole.staff)
    sara.full_name = "Sara Ali"
    db.commit()
    call = make_call_log(db, tenant)
    assert admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"user_ids": [sara.id]}).status_code == 200
    (item,) = _history(admin_client, call)
    assert item["changed"] is False and item["to"] == "sara@old.example"
    sara.email = "sara@new.example"
    db.commit()
    (item,) = _history(admin_client, call)
    assert item["changed"] is True and item["to"] == "sara@old.example" and item["result"] == "sent"
    assert item["kind"] == "share" and item["intended"]["name"] == "Sara Ali" and item["by"] == admin.full_name and item["by_email"] == "admin@test.com"
    assert item["at"].endswith("Z") or item["at"].endswith("+00:00")


def test_the_organisations_own_address_is_compared_ignoring_case(db, tenant, super_admin, admin_client, outbox):
    tenant.notification_email = "Front@Acme.example"
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    assert deliver_call_summary(db, tenant, call)[0]
    (item,) = _history(admin_client, call)
    assert item["by"] is None and item["intended"] == {"type": "org"} and item["changed"] is False
    tenant.notification_email = "someone-else@acme.example"
    db.commit()
    assert _history(admin_client, call)[0]["changed"] is True


def test_a_staff_person_and_a_department_are_compared_with_what_is_saved_now(db, tenant, admin_client):
    tenant.staff_directory = [
        {"name": "Sara Ali", "extension": "1", "department": "sales", "email": "sara@acme.example", "send_notes": "always"}]
    call = make_call_log(db, tenant)
    for to, intended in (("sara@acme.example", deliveries.staff("Sara Ali")),
                         ("old@acme.example", deliveries.staff("Sara Ali")),
                         ("sara@acme.example", deliveries.department("sales")),
                         ("gone@acme.example", deliveries.department("sales"))):
        deliveries.record(db, tenant.id, call.id, kind="transfer_notes", result="sent", to=to, intended=intended)
    items = _history(admin_client, call)
    assert [(i["to"], i["changed"]) for i in reversed(items)] == [
        ("sara@acme.example", False), ("old@acme.example", True), ("sara@acme.example", False), ("gone@acme.example", True)]


def test_a_line_with_no_known_recipient_or_address_is_never_a_changed_one(db, tenant, admin_client):
    call = make_call_log(db, tenant)
    deliveries.record(db, tenant.id, call.id, kind="meeting_notes", result="not_sent", to=None, intended=None,
                      reason="Nobody matched")
    deliveries.record(db, tenant.id, call.id, kind="transfer_notes", result="not_sent", to=None,
                      intended=deliveries.department("sales"), reason="No address")
    items = _history(admin_client, call)
    assert [i["changed"] for i in items] == [False, False]
    assert items[0]["intended"]["name"] == "sales" and items[1]["intended"] is None


def test_without_the_audit_right_the_history_hides_addresses_and_reasons(viewer_client, db, tenant):
    call = make_call_log(db, tenant)
    deliveries.record(db, tenant.id, call.id, kind="share", result="failed", to="sara@test.com",
                      intended={"type": "member", "id": 1, "name": "Sara Ali"}, reason="Mailbox unavailable: 550")
    (item,) = _history(viewer_client, call)
    assert "to" not in item and "reason" not in item
    assert item["intended"]["name"] == "Sara Ali" and item["result"] == "failed" and item["changed"] is True


def test_the_newest_line_comes_first_and_other_actions_are_left_out(db, tenant, admin_client):
    call = make_call_log(db, tenant)
    for to in ("a@x.example", "b@x.example"):
        deliveries.record(db, tenant.id, call.id, kind="summary", result="sent", to=to, intended=deliveries.org(tenant))
    other = make_call_log(db, tenant)
    deliveries.record(db, tenant.id, other.id, kind="summary", result="sent", to="c@x.example",
                      intended=deliveries.org(tenant))
    assert [i["to"] for i in _history(admin_client, call)] == ["b@x.example", "a@x.example"]


def test_another_organisations_call_history_is_not_found(admin_client, db, bluebay):
    call = make_call_log(db, bluebay)
    assert admin_client.get(f"/api/call-logs/{call.id}/deliveries").status_code == 404


def test_an_operator_can_read_a_calls_history(super_admin_client, db, tenant):
    call = make_call_log(db, tenant)
    deliveries.record(db, tenant.id, call.id, kind="summary", result="sent", to="a@x.example",
                      intended=deliveries.org(tenant))
    assert _history(super_admin_client, call)[0]["to"] == "a@x.example"


def _old_line(db, tenant, call, details):
    from backend.services import audit_service
    audit_service.record(db, "call_logs.email_failed", tenant_id=tenant.id, outcome="failure", target_type="call_log",
                         target_id=call.id, details=details)
    db.commit()


def test_a_line_from_before_the_history_still_reads_properly(db, tenant, admin_client):
    call = make_call_log(db, tenant)
    _old_line(db, tenant, call, {"to": "a@acme.example", "reason": "Mailbox full"})
    _old_line(db, tenant, call, {"to": "s@acme.example", "reason": "Mailbox full", "department": "sales"})
    _old_line(db, tenant, call, {"to": "o@acme.example", "reason": "Mailbox full", "person": "Omar"})
    newest, middle, oldest = _history(admin_client, call)
    assert oldest["result"] == "failed" and oldest["intended"] is None and oldest["kind"] is None
    assert middle["result"] == "failed" and middle["intended"] == deliveries.department("sales")
    assert newest["intended"] == deliveries.staff("Omar")


def test_a_colleagues_email_is_only_for_those_who_can_read_the_audit_log(viewer_client, db, tenant, admin):
    admin.full_name = "Ada Admin"
    db.commit()
    call = make_call_log(db, tenant)
    deliveries.record(db, tenant.id, call.id, kind="share", result="sent", to="sara@test.com",
                      intended=deliveries.staff("Sara"), actor=admin)
    (item,) = _history(viewer_client, call)
    assert item["by"] == "Ada Admin" and "by_email" not in item and "admin@test.com" not in str(item)
