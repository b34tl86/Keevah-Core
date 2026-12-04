"""Your own name, phone and email; administrators editing someone's; devices; recent activity."""
import pytest
from fastapi.testclient import TestClient

from backend.models import AuditEvent, UserRole
from backend.services import device_info
from tests.conftest import DEFAULT_PASSWORD, code_in, csrf_headers, login, make_user

H = {"X-CSRF-Token": "test-csrf-token"}


# ------------------------------------------------------------------ profile

def test_profile_update_answers_the_same_shape(staff_client, tenant):
    body = staff_client.put("/auth/profile", json={"full_name": "Sam Staff"}, headers=H).json()
    assert {"memberships", "active", "is_super_admin"} <= set(body)
    assert body["active"]["tenant_id"] == tenant.id and body["full_name"] == "Sam Staff"


def test_anyone_can_change_their_own_name_and_phone(viewer_client, db, viewer):
    resp = viewer_client.put("/auth/profile", json={"full_name": "Vera Viewer", "phone": "+971 50 123 4567"}, headers=H)
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Vera Viewer" and resp.json()["phone"] == "+971501234567"
    assert viewer_client.get("/auth/me").json()["phone"] == "+971501234567"
    cleared = viewer_client.put("/auth/profile", json={"phone": ""}, headers=H)
    assert cleared.json()["phone"] is None


@pytest.mark.parametrize("phone", ["0501234567", "+0501234567", "+12", "call me"])
def test_phone_numbers_need_the_country_code(viewer_client, phone):
    resp = viewer_client.put("/auth/profile", json={"phone": phone}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"][0]["loc"] == ["body", "phone"]


def test_role_and_organisation_are_not_yours_to_change(viewer_client):
    for body in ({"role": "admin"}, {"tenant_id": 2}, {"is_active": False}, {"email": "x@y.com"}):
        assert viewer_client.put("/auth/profile", json=body, headers=H).status_code == 422


# ------------------------------------------------------------------ operator time zone

def test_an_operator_sets_and_clears_their_time_zone_and_it_is_audited(super_admin_client, db, super_admin):
    resp = super_admin_client.put("/auth/profile", json={"time_zone": "Asia/Dubai"}, headers=H)
    assert resp.status_code == 200 and resp.json()["own_time_zone"] == "Asia/Dubai"
    assert resp.json()["time_zone"] == "Asia/Dubai"
    db.refresh(super_admin)
    assert super_admin.time_zone == "Asia/Dubai"
    event = db.query(AuditEvent).filter_by(action="auth.profile_updated").order_by(AuditEvent.id.desc()).first()
    assert event.details["changes"]["time_zone"] == [None, "Asia/Dubai"]
    assert super_admin_client.put("/auth/profile", json={"time_zone": ""}, headers=H).json()["time_zone"] == "UTC"
    db.refresh(super_admin)
    assert super_admin.time_zone is None


@pytest.mark.parametrize("zone", ["Mars/Olympus", "../etc/passwd", "x" * 65, "localtime", "posixrules", "Etc", "posix/UTC"])
def test_an_unknown_time_zone_is_refused(super_admin_client, zone):
    resp = super_admin_client.put("/auth/profile", json={"time_zone": zone}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"][0]["loc"] == ["body", "time_zone"]


def test_members_cannot_set_a_time_zone(viewer_client, admin_client, db, viewer):
    for client in (viewer_client, admin_client):
        assert client.put("/auth/profile", json={"time_zone": "Asia/Dubai"}, headers=H).status_code == 403
    db.refresh(viewer)
    assert viewer.time_zone is None


# ------------------------------------------------------------------ email

def _request_email(client, email, password=DEFAULT_PASSWORD):
    return client.post("/auth/email/request", json={"new_email": email, "current_password": password},
                       headers=csrf_headers(client))


def test_changing_your_email_needs_your_password(viewer_client, no_mail_server):
    assert _request_email(viewer_client, "new@test.com", "Wrong!Pass123").status_code == 400


def test_without_an_email_server_the_password_is_enough(app, db, viewer, no_mail_server):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, viewer.email)
    login(phone, viewer.email)
    resp = _request_email(desk, "New.Address@Test.com")
    assert resp.json() == {"status": "changed"}
    assert desk.get("/auth/me").json()["email"] == "new.address@test.com"
    assert phone.get("/auth/me").status_code == 401  # signed out: the sign-in name changed
    assert login(TestClient(app), "new.address@test.com").json()["status"] == "signed_in"


def test_with_an_email_server_a_code_goes_to_the_new_address(app, db, viewer, mail_server):
    desk = TestClient(app)
    login(desk, viewer.email)
    assert _request_email(desk, "new@test.com").json() == {"status": "code_sent"}
    assert desk.get("/auth/me").json()["email"] == viewer.email  # not until confirmed
    (sent,) = mail_server
    assert sent["to"] == "new@test.com"
    assert desk.post("/auth/email/confirm", json={"code": "999999" if code_in(sent) != "999999" else "111111"},
                     headers=csrf_headers(desk)).status_code == 400
    resp = desk.post("/auth/email/confirm", json={"code": code_in(sent)}, headers=csrf_headers(desk))
    assert resp.status_code == 200 and resp.json()["email"] == "new@test.com"
    assert mail_server[-1]["to"] == "viewer@test.com"  # a notice to the old address


def test_an_address_someone_else_uses_is_refused(viewer_client, admin, no_mail_server):
    resp = _request_email(viewer_client, admin.email)
    assert resp.status_code == 409


def test_email_changes_are_audited(viewer_client, db, viewer, no_mail_server):
    _request_email(viewer_client, "new@test.com")
    db.expire_all()
    event = db.query(AuditEvent).filter_by(action="auth.email_changed").one()
    assert event.details == {"from": "viewer@test.com", "to": "new@test.com"}


# ------------------------------------------------------------------ administrators

def test_admins_can_change_someones_email_and_phone(admin_client, app, db, viewer):
    phone = TestClient(app)
    login(phone, viewer.email)
    resp = admin_client.put(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/account", json={"email": "Desk@Test.com", "phone": "00447700900123"},
                            headers=H)
    assert resp.status_code == 200
    assert resp.json()["email"] == "desk@test.com" and resp.json()["phone"] == "+447700900123"
    assert phone.get("/auth/me").status_code == 401  # their sign-in name changed
    db.expire_all()
    event = db.query(AuditEvent).filter_by(action="user.updated").one()
    assert event.details["changes"]["email"] == ["viewer@test.com", "desk@test.com"]


def test_admins_change_their_own_email_from_my_account(admin_client, admin):
    resp = admin_client.put(f"/api/tenants/{admin.tenant_id}/members/{admin.id}/account", json={"email": "me@test.com"}, headers=H)
    assert resp.status_code == 400


def test_a_taken_address_is_a_conflict_for_admins_too(admin_client, db, viewer, admin, tenant):
    other = make_user(db, "other@test.com", UserRole.viewer, tenant)
    resp = admin_client.put(f"/api/tenants/{other.tenant_id}/members/{other.id}/account", json={"email": viewer.email}, headers=H)
    assert resp.status_code == 409


def test_new_users_can_have_a_phone(admin_client, tenant):
    body = {"email": "desk@test.com", "password": "C0rrect!Horse99", "full_name": "Front Desk", "role": "staff",
            "invite": False, "phone": "+971 4 123 4567"}
    resp = admin_client.post(f"/api/tenants/{tenant.id}/members", json=body, headers=H)
    assert resp.status_code == 201 and resp.json()["phone"] == "+97141234567"


# ------------------------------------------------------------------ devices

@pytest.mark.parametrize(("agent", "label"), [
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 Version/17.5 Safari/605.1.15", "Safari on macOS"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Version/17.5 Mobile/15E148 Safari/604.1",
     "Safari on iOS"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36 Edg/130.0", "Edge on Windows"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0", "Firefox on Linux"),
    ("Mozilla/5.0 (Linux; Android 14) Chrome/130.0 Mobile Safari/537.36", "Chrome on Android"),
    ("", "Unknown device"), (None, "Unknown device"), ("x" * 10_000, "Unknown device"),
])
def test_devices_get_a_readable_name(agent, label):
    assert device_info.describe(agent) == label


def test_you_can_sign_out_one_other_device(app, db, viewer):
    desk = TestClient(app, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36"})
    phone = TestClient(app, headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) Safari/604.1"})
    login(desk, viewer.email)
    login(phone, viewer.email)
    devices = desk.get("/auth/sessions").json()
    assert {d["device"] for d in devices} == {"Chrome on Windows", "Safari on iOS"}
    this = next(d for d in devices if d["current"])
    other = next(d for d in devices if not d["current"])
    assert desk.delete(f"/auth/sessions/{this['id']}", headers=csrf_headers(desk)).status_code == 400
    assert desk.delete(f"/auth/sessions/{other['id']}", headers=csrf_headers(desk)).status_code == 200
    assert phone.get("/auth/me").status_code == 401 and desk.get("/auth/me").status_code == 200
    assert desk.delete("/auth/sessions/0123456789abcdef", headers=csrf_headers(desk)).status_code == 404


def test_you_cannot_sign_out_someone_elses_device(app, viewer, admin):
    theirs = TestClient(app)
    login(theirs, admin.email)
    their_id = theirs.get("/auth/sessions").json()[0]["id"]
    mine = TestClient(app)
    login(mine, viewer.email)
    assert mine.delete(f"/auth/sessions/{their_id}", headers=csrf_headers(mine)).status_code == 404
    assert theirs.get("/auth/me").status_code == 200


# ------------------------------------------------------------------ activity

def test_activity_shows_your_own_sign_ins_including_failed_ones(app, viewer, admin):
    login(TestClient(app), viewer.email, "Wrong!Pass123")
    login(TestClient(app), admin.email)  # someone else's sign-in: not shown
    desk = TestClient(app)
    login(desk, viewer.email)
    feed = desk.get("/auth/activity").json()
    assert [e["summary"] for e in feed] == ["Signed in", "Sign-in attempt with a wrong password"]
    assert set(feed[0]) == {"id", "at", "action", "outcome", "summary", "ip", "device"}


def test_activity_shows_what_an_administrator_did_to_your_account(admin_client, app, viewer):
    admin_client.put(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/account", json={"password": "An0ther!Passw0rd"}, headers=H)
    desk = TestClient(app)
    login(desk, viewer.email, "An0ther!Passw0rd")
    summaries = [e["summary"] for e in desk.get("/auth/activity").json()]
    assert "An administrator reset your password" in summaries


def test_an_admins_own_feed_does_not_list_what_they_did_to_others(admin_client, viewer):
    admin_client.put(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/account", json={"full_name": "Renamed"}, headers=H)
    summaries = [e["summary"] for e in admin_client.get("/auth/activity").json()]
    assert "An administrator changed your details" not in summaries


def test_migrations_add_the_new_columns_to_an_old_database(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR)"))
        conn.execute(text("CREATE TABLE user_sessions (id VARCHAR PRIMARY KEY, user_id INTEGER)"))
    run_migrations(eng)
    run_migrations(eng)  # idempotent
    with eng.connect() as conn:
        users = {r[1] for r in conn.execute(text("PRAGMA table_info(users)"))}
        sessions = {r[1] for r in conn.execute(text("PRAGMA table_info(user_sessions)"))}
    assert "phone" in users and {"device_label", "ip"} <= sessions


def test_with_an_email_server_a_taken_address_looks_the_same_and_gets_nothing(viewer_client, admin, mail_server):
    resp = _request_email(viewer_client, admin.email)
    assert resp.status_code == 200 and resp.json() == {"status": "code_sent"}
    assert mail_server == []


def test_a_reset_code_sent_to_the_old_address_stops_working(app, db, viewer, mail_server):
    from tests.test_password_reset import _confirm, _request

    public = TestClient(app)
    _request(public, viewer.email)
    reset_code = code_in(mail_server[-1])
    desk = TestClient(app)
    login(desk, viewer.email)
    _request_email(desk, "moved@test.com")
    desk.post("/auth/email/confirm", json={"code": code_in(mail_server[-1])}, headers=csrf_headers(desk))
    assert _confirm(public, "moved@test.com", reset_code).status_code == 400


def test_activity_shows_a_reset_done_from_the_server(app, db, viewer):
    from scripts.reset_two_step import reset
    from tests.conftest import enrol_two_step

    enrol_two_step(db, viewer)
    reset(db, viewer.email)
    desk = TestClient(app)
    login(desk, viewer.email)
    summaries = [e["summary"] for e in desk.get("/auth/activity").json()]
    assert "An administrator reset your two-step sign-in" in summaries


def test_activity_never_shows_a_previous_owner_of_the_address(app, db, tenant):
    from datetime import timedelta

    from backend.database import utcnow
    from backend.models import AuditEvent

    db.add(AuditEvent(action="auth.login_failed", outcome="failure", subject="reused@test.com", ip="203.0.113.9",
                      created_at=utcnow() - timedelta(days=30), details={}))
    db.commit()
    make_user(db, "reused@test.com", UserRole.viewer, tenant)
    desk = TestClient(app)
    login(desk, "reused@test.com")
    assert [e["summary"] for e in desk.get("/auth/activity").json()] == ["Signed in"]
