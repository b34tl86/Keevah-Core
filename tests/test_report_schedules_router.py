"""Scheduled report emails (Project 3): the HTTP routes over the schedule rules."""
from datetime import date

from sqlalchemy import select

from backend.database import utcnow
from backend.models import AuditEvent, ReportScheduleRecipient, ReportScheduleRun
from tests.schedule_helpers import last_audit, make_schedule, make_template, mid

H = {"X-CSRF-Token": "test-csrf-token"}


def test_schedule_refused_in_all_organisations_view(super_admin_client):
    assert super_admin_client.post("/api/report-schedules", json={}, headers=H).status_code == 422
    assert super_admin_client.get("/api/report-schedules").json()["detail"] == "Choose an organisation"


def test_schedule_changes_are_audited(owner_client, db, tenant, owner):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    created = owner_client.post("/api/report-schedules", headers=H, json={
        "template_id": t.id, "every": "day", "at": "08:00", "recipients": [mid(owner)]})
    assert created.status_code == 201 and created.json()["status"] == "active"
    sid = created.json()["id"]
    assert owner_client.put(f"/api/report-schedules/{sid}", headers=H, json={
        "every": "week", "at": "07:30", "weekday": 4, "recipients": [mid(owner)]}).status_code == 200
    assert owner_client.post(f"/api/report-schedules/{sid}/pause", headers=H).json()["paused_reason"] == "by_owner"
    assert owner_client.post(f"/api/report-schedules/{sid}/resume", headers=H).json()["status"] == "active"
    assert owner_client.delete(f"/api/report-schedules/{sid}", headers=H).status_code == 204
    actions = db.scalars(select(AuditEvent.action).where(AuditEvent.target_type == "report_schedule")
                         .order_by(AuditEvent.id)).all()
    assert actions == ["reports.schedule_created", "reports.schedule_changed", "reports.schedule_paused",
                       "reports.schedule_resumed", "reports.schedule_deleted"]


def test_send_now_limited_to_three_an_hour(owner_client, db, tenant, owner):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
    for _ in range(3):  # three manual runs already this hour
        db.add(ReportScheduleRun(tenant_id=tenant.id, schedule_id=s.id, manual=True, status="sent",
                                 period_first_day=date(2026, 11, 24), period_last_day=date(2026, 11, 24),
                                 intended_at=utcnow()))
    db.commit()
    r = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
    assert r.status_code == 429 and r.json()["detail"].startswith("Send now works 3 times an hour")


def test_send_now_twice_queues_one_send(owner_client, db, tenant, owner):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
    first = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
    second = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
    assert first.status_code == second.status_code == 202
    assert first.json() == {"queued": True}
    db.refresh(s)
    assert s.send_now_at is not None
    assert owner_client.get(f"/api/report-schedules?template_id={s.template_id}").json()[0]["send_now_pending"]


def test_send_now_limit_survives_delete_and_recreate(owner_client, db, tenant, owner):
    t = make_template(db, tenant, owner)
    for _ in range(10):  # ten schedules, one Send now each
        s = make_schedule(db, t, owner, [owner])
        assert owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H).status_code == 202
        assert owner_client.delete(f"/api/report-schedules/{s.id}", headers=H).status_code == 204
    fresh = make_schedule(db, t, owner, [owner])
    r = owner_client.post(f"/api/report-schedules/{fresh.id}/send-now", headers=H)
    assert r.status_code == 429 and "10 times an hour across your schedules" in r.json()["detail"]


def test_list_shows_only_own_schedules(admin_client, super_admin_client, db, tenant, owner):
    t = make_template(db, tenant, owner, share_departments=["billing"])
    make_schedule(db, t, owner, [owner])
    for client in (admin_client, super_admin_client):
        r = client.get(f"/api/report-schedules?template_id={t.id}&tenant_id={tenant.id}")
        assert r.status_code == 200 and r.json() == []


def test_recipients_for_colleagues_private_template_is_404(admin_client, db, tenant, owner):
    private = make_template(db, tenant, owner)  # Admins hold reports.share
    assert admin_client.get(f"/api/report-schedules/recipients?template_id={private.id}").status_code == 404


def test_unsubscribe_deletes_row_and_audits(manager_client, db, tenant, owner, manager):
    s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner, manager])
    [row] = manager_client.get("/auth/report-emails").json()
    assert row["template_name"] == "Weekly calls" and row["owner_name"] == "Owner"
    assert set(row) == {"id", "organisation", "template_name", "every", "at", "weekday", "monthday", "owner_name"}
    assert manager_client.delete(f"/auth/report-emails/{row['id']}", headers=H).status_code == 204
    assert manager_client.get("/auth/report-emails").json() == []
    event = last_audit(db, "reports.schedule_unsubscribed")
    assert event.details == {"schedule_id": s.id, "template_id": s.template_id}
    assert event.tenant_id == tenant.id and event.actor_id == manager.id and event.actor_role == "manager"
    assert db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.membership_id == mid(manager))) is None
    assert db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.membership_id == mid(owner)))


def test_cannot_unsubscribe_someone_else(staff_client, db, tenant, owner, manager):
    s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [manager])
    rid = db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.schedule_id == s.id))
    r = staff_client.delete(f"/auth/report-emails/{rid}", headers=H)
    assert r.status_code == 404 and r.json()["detail"] == "Not found"
    assert staff_client.get("/auth/report-emails").json() == []
    assert db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.id == rid)) == rid
    assert staff_client.delete("/auth/report-emails/999999", headers=H).status_code == 404


def test_report_emails_need_sign_in(client):
    assert client.get("/auth/report-emails").status_code == 401
    assert client.delete("/auth/report-emails/1", headers=H).status_code in (401, 403)


def test_report_emails_span_organisations_ordered_and_show_only_own_rows(manager_client, db, tenant, owner, manager):
    from backend.models import MemberRole
    from tests.conftest import add_membership, make_member, make_tenant

    other = make_tenant(db, "Acme", "acme")
    their_owner = make_member(db, other, "owner@acme.test", MemberRole.owner)
    add_membership(db, manager, other, MemberRole.manager)
    t1 = make_template(db, tenant, owner, share_departments=["billing"], name="Zeta")
    t2 = make_template(db, other, their_owner, share_departments=["billing"], name="Alpha")
    make_schedule(db, t1, owner, [owner, manager])
    make_schedule(db, t2, their_owner, [their_owner, manager])
    rows = manager_client.get("/auth/report-emails").json()
    assert [(r["organisation"], r["template_name"]) for r in rows] == sorted(
        [(tenant.name, "Zeta"), ("Acme", "Alpha")])
    assert len(rows) == 2


def test_an_owner_without_a_full_name_is_a_colleague_never_an_address(manager_client, db, tenant, owner, manager):
    owner.full_name = ""
    db.commit()
    make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner, manager])
    [row] = manager_client.get("/auth/report-emails").json()
    assert row["owner_name"] == "A colleague"


def test_pausing_a_schedule_that_is_not_active_leaves_it_as_it_is(owner_client, db, tenant, owner):
    s = make_schedule(db, make_template(db, tenant, owner), owner, [owner], status="paused",
                      paused_reason="failures", next_run_at=None)
    r = owner_client.post(f"/api/report-schedules/{s.id}/pause", headers=H)
    assert r.status_code == 200 and (r.json()["status"], r.json()["paused_reason"]) == ("paused", "failures")
    assert db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_paused")).all() == []
