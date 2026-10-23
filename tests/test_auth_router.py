from backend.models import UserRole
from tests.conftest import DEFAULT_PASSWORD, csrf_headers, login, make_user, set_cookie


def _set_cookie_headers(resp, name):
    return [h for h in resp.headers.get_list("set-cookie") if h.startswith(f"{name}=")]


def test_login_page_renders_and_sets_csrf_cookie(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "Sign in" in resp.text
    assert resp.cookies.get("csrf_token")


def test_pages_declare_a_favicon_that_exists(client):
    assert 'rel="icon" href="/static/favicon.svg"' in client.get("/login").text
    assert client.get("/static/favicon.svg").status_code == 200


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


def test_reused_refresh_token_revokes_session(client, admin):
    login(client, admin.email)
    old_refresh = client.cookies.get("refresh_token")
    client.post("/auth/refresh", headers=csrf_headers(client))
    set_cookie(client, "refresh_token", old_refresh, path="/auth")
    assert client.post("/auth/refresh", headers=csrf_headers(client)).status_code == 401
    # The legitimately rotated session is now revoked too.
    assert client.get("/auth/me").status_code == 401


def test_rate_limit_on_login(client):  # Review Focus #5
    for _ in range(5):
        login(client, "x@x.com", "Wrong!Password1")
    resp = login(client, "x@x.com", "Wrong!Password1")
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0
