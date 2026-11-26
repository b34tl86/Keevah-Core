"""Scheduled report emails (Project 3): the HTTP routes over the schedule rules."""
from datetime import date

from sqlalchemy import select

from backend.database import utcnow
from backend.models import AuditEvent, ReportScheduleRun
from tests.schedule_helpers import make_schedule, make_template, mid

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
