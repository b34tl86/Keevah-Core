"""Audit log types, filters, CSV export and a person's activity (#71)."""
import csv
import io
from datetime import datetime

from sqlalchemy import select

from backend.models import AuditEvent, MemberRole
from backend.services import audit_service
from backend.services.audit_types import GROUPS
from tests.conftest import make_call_log, make_member


def _events(db, action=None):
    db.expire_all()
    query = select(AuditEvent).order_by(AuditEvent.id)
    if action:
        query = query.where(AuditEvent.action == action)
    return db.scalars(query).all()


def _line(db, tenant, action, actor=None, outcome="success", call=None, created_at=None):
    event = audit_service.record(
        db, action, tenant_id=tenant.id if tenant else None, actor=actor, outcome=outcome,
        target_type="call_log" if call else None, target_id=call.id if call else None)
    if created_at:
        event.created_at = created_at
    db.commit()
    return event


def _ids(client, path="/api/audit-events", **params):
    return [e["id"] for e in client.get(path, params=params).json()["items"]]


def test_each_type_finds_its_lines(admin_client, db, tenant):
    pairs = [("signins", "auth.login"), ("calls", "call_logs.viewed"), ("messages", "call_logs.email_sent"),
             ("exports", "call_logs.exported"), ("users", "user.invited"), ("settings", "settings.updated")]
    for _, action in pairs:
        _line(db, tenant, action)
    # a sign-in line of a member carries no organisation; this one belongs to the org directly
    for group, action in pairs:
        found = [e["action"] for e in admin_client.get("/api/audit-events", params={"category": group}).json()["items"]]
        assert found == [action], group


def test_old_category_keys_still_work(admin_client, db, tenant):
    _line(db, tenant, "call_logs.viewed")
    _line(db, tenant, "user.invited")
    assert [e["action"] for e in admin_client.get("/api/audit-events", params={"category": "call_logs"}).json()["items"]] \
        == ["call_logs.viewed"]
    assert admin_client.get("/api/audit-events", params={"category": "nonsense"}).status_code == 422


def test_the_report_export_prefix_escapes_its_underscore(admin_client, db, tenant):
    wanted = _line(db, tenant, "reports.export_calls")
    _line(db, tenant, "reports.exportXcalls")
    assert _ids(admin_client, category="exports") == [wanted.id]


def test_skipped_is_an_outcome(admin_client, db, tenant):
    skipped = _line(db, tenant, "call_logs.email_not_sent", outcome="skipped")
    _line(db, tenant, "call_logs.email_sent")
    assert _ids(admin_client, outcome="skipped") == [skipped.id]


def test_person_call_result_and_dates_filter_together(admin_client, db, tenant, staff):
    sara = staff
    other = make_member(db, tenant, "other@test.com", MemberRole.staff)
    call = make_call_log(db, tenant)
    other_call = make_call_log(db, tenant)
    day = datetime(2026, 12, 20, 12, 0)
    expected = _line(db, tenant, "call_logs.email_failed", sara, "failure", call, day)
    _line(db, tenant, "call_logs.email_failed", other, "failure", call, day)               # another person
    _line(db, tenant, "call_logs.email_failed", sara, "failure", other_call, day)          # another call
    _line(db, tenant, "call_logs.email_sent", sara, "success", call, day)                  # another result
    _line(db, tenant, "call_logs.email_failed", sara, "failure", call, datetime(2026, 12, 19, 12, 0))  # another day
    params = {"person": sara.id, "call": call.id, "outcome": "failure", "date_from": "2026-12-20",
              "date_to": "2026-12-20"}
    assert _ids(admin_client, **params) == [expected.id]


def test_a_persons_sign_ins_show_in_their_filtered_list(admin_client, db, tenant, staff):
    login = _line(db, None, "auth.login", staff)
    assert _ids(admin_client, person=staff.id) == [login.id]


def test_a_person_outside_the_organisation_gives_no_rows(admin_client, db, tenant, outsider, bluebay):
    _line(db, bluebay, "settings.updated", outsider)
    _line(db, None, "auth.login", outsider)
    assert _ids(admin_client, person=outsider.id) == []


def test_an_operator_can_filter_by_any_person(super_admin_client, db, outsider, bluebay):
    line = _line(db, bluebay, "settings.updated", outsider)
    assert _ids(super_admin_client, person=outsider.id) == [line.id]


def test_the_csv_export_uses_the_same_filters_and_is_itself_logged(admin_client, db, tenant, staff):
    call = make_call_log(db, tenant)
    _line(db, tenant, "call_logs.email_sent", staff, call=call)
    _line(db, tenant, "call_logs.viewed", staff, call=call)
    r = admin_client.get("/api/audit-events/export", params={"category": "messages"})
    assert r.status_code == 200
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert list(rows[0]) == ["time", "person", "role", "type", "action", "result", "call", "ip"]
    assert rows and {row["action"] for row in rows} <= set(GROUPS["messages"])
    assert rows[0]["person"] == staff.email and rows[0]["call"] == str(call.id) and rows[0]["type"] == "messages"
    assert _events(db, "audit.exported")[0].details == {"filters": {"category": "messages"}, "rows": len(rows)}


def test_the_operator_csv_names_the_organisation(super_admin_client, db, tenant):
    _line(db, tenant, "settings.updated")
    rows = list(csv.DictReader(io.StringIO(super_admin_client.get("/api/audit-events/export").text)))
    assert rows[0]["organisation"] == tenant.name


def test_the_csv_neutralises_spreadsheet_formulas(admin_client, db, tenant):
    event = audit_service.record(db, "settings.updated", tenant_id=tenant.id)
    event.actor_email = "=HYPERLINK(\"http://x\")"
    db.commit()
    rows = list(csv.DictReader(io.StringIO(admin_client.get("/api/audit-events/export").text)))
    assert rows[0]["person"].startswith("'=")


def test_no_one_sees_another_organisations_activity(admin_client, db, tenant, bluebay, outsider):
    b_call = make_call_log(db, bluebay)
    b_line = _line(db, bluebay, "call_logs.viewed", outsider, call=b_call)
    b_login = _line(db, None, "auth.login", outsider)
    secrets = {b_line.id, b_login.id}
    for params in ({"tenant_id": bluebay.id}, {"person": outsider.id}, {"call": b_call.id},
                   {"tenant_id": bluebay.id, "person": outsider.id, "call": b_call.id}):
        r = admin_client.get("/api/audit-events", params=params)
        assert not secrets & {e["id"] for e in r.json().get("items", [])}, params
        e = admin_client.get("/api/audit-events/export", params=params)
        assert "outsider@bluebay.test" not in e.text, params
    assert admin_client.get(f"/api/audit-events/people/{outsider.id}").status_code == 404


def test_a_persons_activity_shows_last_sign_in_and_last_active(admin_client, db, tenant, staff):
    staff.last_login_at = datetime(2026, 12, 18, 8, 0)
    db.commit()
    _line(db, tenant, "call_logs.viewed", staff, created_at=datetime(2026, 12, 19, 9, 0))
    _line(db, tenant, "call_logs.viewed", staff, created_at=datetime(2026, 12, 20, 10, 30))
    body = admin_client.get(f"/api/audit-events/people/{staff.id}").json()
    assert body == {"user_id": staff.id, "email": staff.email, "name": staff.full_name,
                    "last_sign_in": "2026-12-18T08:00:00", "last_active": "2026-12-20T10:30:00"}


def test_a_person_who_never_did_anything_has_no_last_active(admin_client, db, staff):
    body = admin_client.get(f"/api/audit-events/people/{staff.id}").json()
    assert body["last_active"] is None and body["last_sign_in"] is None


def test_an_operator_sees_anyone(super_admin_client, outsider):
    assert super_admin_client.get(f"/api/audit-events/people/{outsider.id}").status_code == 200
    assert super_admin_client.get("/api/audit-events/people/999999").status_code == 404


def test_without_the_audit_right_the_export_and_person_view_are_refused(viewer_client, staff):
    assert viewer_client.get("/api/audit-events/export").status_code == 403
    assert viewer_client.get(f"/api/audit-events/people/{staff.id}").status_code == 403
