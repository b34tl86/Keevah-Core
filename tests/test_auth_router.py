from datetime import timedelta

from fastapi.testclient import TestClient

from backend.models import MemberRole, UserRole
from backend.permissions import DEFAULT_ACCESS, Cap, effective_caps
from backend.services import session_service
from tests.conftest import (
    DEFAULT_PASSWORD,
    add_membership,
    authenticate,
    csrf_headers,
    login,
    make_member,
    make_tenant,
    make_user,
    set_cookie,
)


def _set_cookie_headers(resp, name):
    return [h for h in resp.headers.get_list("set-cookie") if h.startswith(f"{name}=")]


def test_login_page_is_served_by_the_dashboard_and_sets_csrf_cookie(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert '<div id=root>' in resp.text
    assert resp.cookies.get("csrf_token")


def test_favicon_is_served_from_the_dashboard_build(client):
    assert client.get("/favicon.svg").status_code == 200


def test_me_includes_the_organisation_name(admin_client, viewer_client, super_admin_client, tenant):
    for c in (admin_client, viewer_client):
        body = c.get("/auth/me").json()
        assert body["tenant_id"] == tenant.id and body["tenant_name"] == "Test Corp"
    body = super_admin_client.get("/auth/me").json()
    assert body["role"] == "super_admin" and body["tenant_id"] is None and body["tenant_name"] is None


def test_login_success_sets_httponly_strict_cookies(client, admin):
    resp = login(client, admin.email)
    assert resp.status_code == 200
    for name in ("access_token", "refresh_token"):
        (cookie,) = _set_cookie_headers(resp, name)
        assert "httponly" in cookie.lower()
        assert "samesite=strict" in cookie.lower()
    (csrf_cookie,) = _set_cookie_headers(resp, "csrf_token")
    assert "httponly" not in csrf_cookie.lower()


def test_login_records_last_login(client, db, admin):
    login(client, admin.email)
    db.refresh(admin)
    assert admin.last_login_at is not None


def test_login_wrong_password_returns_401(client, admin):
    resp = login(client, admin.email, "Wrong!Password1")
    assert resp.status_code == 401
    assert "access_token" not in resp.cookies


def test_login_unknown_email_gives_same_error_as_wrong_password(client, admin):
    wrong_pw = login(client, admin.email, "Wrong!Password1")
    unknown = login(client, "nobody@test.com")
    assert unknown.status_code == 401
    assert unknown.json() == wrong_pw.json()


def test_login_email_is_case_insensitive(client, admin):
    assert login(client, admin.email.upper()).status_code == 200


def test_inactive_user_cannot_login(client, db, tenant):
    make_user(db, "gone@test.com", UserRole.viewer, tenant, is_active=False)
    assert login(client, "gone@test.com").status_code == 401


def test_login_rejects_unexpected_fields(client, admin):
    client.get("/login")
    resp = client.post(
        "/auth/login",
        json={"email": admin.email, "password": DEFAULT_PASSWORD, "role": "super_admin"},
        headers=csrf_headers(client),
    )
    assert resp.status_code == 422


def test_login_requires_csrf_header(client, admin):
    client.get("/login")
    resp = client.post("/auth/login", json={"email": admin.email, "password": DEFAULT_PASSWORD})
    assert resp.status_code == 403


def test_me_requires_authentication(client):
    assert client.get("/auth/me").status_code == 401


def test_me_returns_current_user(client, admin):
    login(client, admin.email)
    body = client.get("/auth/me").json()
    assert body["email"] == admin.email
    assert body["role"] == "admin"
    assert "hashed_password" not in body


def test_logout_revokes_existing_access_token(client, admin):  # Review Focus #2
    login(client, admin.email)
    stolen = client.cookies.get("access_token")
    assert client.post("/auth/logout", headers=csrf_headers(client)).status_code == 200
    assert client.get("/auth/me").status_code == 401
    set_cookie(client, "access_token", stolen)
    assert client.get("/auth/me").status_code == 401


def test_refresh_rotates_tokens(client, admin):
    login(client, admin.email)
    old_refresh = client.cookies.get("refresh_token")
    resp = client.post("/auth/refresh", headers=csrf_headers(client))
    assert resp.status_code == 200
    assert client.cookies.get("refresh_token") != old_refresh
    assert client.get("/auth/me").status_code == 200


def test_two_devices_stay_signed_in(app, admin):
    """Review C2: a second login must not turn the first device's refresh into a 'theft' revocation."""
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    assert desk.post("/auth/refresh", headers=csrf_headers(desk)).status_code == 200
    assert phone.get("/auth/me").status_code == 200
    assert phone.post("/auth/refresh", headers=csrf_headers(phone)).status_code == 200
    assert desk.get("/auth/me").status_code == 200


def test_concurrent_refresh_within_grace_window_is_accepted(client, admin):
    login(client, admin.email)
    old_refresh = client.cookies.get("refresh_token")
    assert client.post("/auth/refresh", headers=csrf_headers(client)).status_code == 200
    set_cookie(client, "refresh_token", old_refresh, path="/auth")  # a second tab raced the first
    assert client.post("/auth/refresh", headers=csrf_headers(client)).status_code == 200
    assert client.get("/auth/me").status_code == 200


def test_replayed_refresh_token_revokes_only_that_session(app, admin, monkeypatch):
    monkeypatch.setattr(session_service, "REUSE_GRACE", timedelta(seconds=-1))  # grace window already over
    stolen_device, other_device = TestClient(app), TestClient(app)
    login(stolen_device, admin.email)
    login(other_device, admin.email)
    old_refresh = stolen_device.cookies.get("refresh_token")
    stolen_device.post("/auth/refresh", headers=csrf_headers(stolen_device))
    set_cookie(stolen_device, "refresh_token", old_refresh, path="/auth")
    assert stolen_device.post("/auth/refresh", headers=csrf_headers(stolen_device)).status_code == 401
    assert stolen_device.get("/auth/me").status_code == 401  # the whole token family is revoked
    assert other_device.get("/auth/me").status_code == 200


def test_logout_ends_only_this_device(app, admin):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    assert desk.post("/auth/logout", headers=csrf_headers(desk)).status_code == 200
    assert desk.get("/auth/me").status_code == 401
    assert phone.get("/auth/me").status_code == 200


def test_rate_limit_on_login(client):  # Review Focus #5
    for _ in range(5):
        login(client, "x@x.com", "Wrong!Password1")
    resp = login(client, "x@x.com", "Wrong!Password1")
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


# ------------------------------------------------------------------ /auth/me: organisations and capabilities

def test_me_for_an_operator(super_admin_client):
    body = super_admin_client.get("/auth/me").json()
    assert (body["is_super_admin"], body["memberships"], body["active"], body["time_zone"], body["role"]) == (
        True, [], None, "UTC", "super_admin")


def test_me_for_a_member_of_one_organisation(staff_client, tenant):
    body = staff_client.get("/auth/me").json()
    assert body["memberships"] == [{"tenant_id": tenant.id, "tenant_name": "Test Corp", "role": "staff",
                                    "time_zone": "UTC"}]
    staff_caps = effective_caps(MemberRole.staff, DEFAULT_ACCESS[MemberRole.staff])  # export off
    assert body["active"]["capabilities"] == sorted(c.value for c in staff_caps)
    assert "calls.export" not in body["active"]["capabilities"] and body["active"]["departments"] is None
    assert (body["role"], body["tenant_id"], body["tenant_name"]) == ("viewer", tenant.id, "Test Corp")


def test_me_names_the_requested_organisation(two_org_client, bluebay):
    """Owner of Harbourline, Staff of Bluebay ("Europe/London")."""
    body = two_org_client.get(f"/auth/me?tenant_id={bluebay.id}").json()
    assert (body["active"]["tenant_id"], body["active"]["role"], body["time_zone"]) == (
        bluebay.id, "staff", "Europe/London")
    assert [m["tenant_name"] for m in body["memberships"]] == ["Bluebay Clinic", "Harbourline Logistics"]


def test_me_falls_back_to_the_first_usable_organisation(two_org_client, tenant):
    resp = two_org_client.get(f"/auth/me?tenant_id={tenant.id}")  # `tenant`: one she isn't in
    assert resp.status_code == 200 and resp.json()["active"]["tenant_name"] == "Bluebay Clinic"


def test_me_lists_only_usable_memberships(app, db, tenant):
    ana = make_member(db, tenant, "ana@test.com", MemberRole.staff)
    add_membership(db, ana, make_tenant(db, "Pending Ltd", "pending"), MemberRole.staff, accepted=False)
    add_membership(db, ana, make_tenant(db, "Off Ltd", "off"), MemberRole.staff, is_active=False)
    closed = make_tenant(db, "Closed Ltd", "closed")
    closed.is_active = False
    db.commit()
    add_membership(db, ana, closed, MemberRole.staff)
    body = authenticate(TestClient(app), ana).get("/auth/me").json()
    assert [m["tenant_id"] for m in body["memberships"]] == [tenant.id]


def test_an_operator_naming_an_organisation_gets_every_capability(super_admin_client, tenant):
    active = super_admin_client.get(f"/auth/me?tenant_id={tenant.id}").json()["active"]
    assert (active["role"], active["capabilities"]) == (None, sorted(c.value for c in Cap))


def test_a_department_limited_member_sees_their_departments(staff_limited_client):
    assert staff_limited_client.get("/auth/me").json()["active"]["departments"] == ["support"]
