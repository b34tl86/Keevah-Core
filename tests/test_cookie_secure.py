"""The Secure flag on the session, refresh, CSRF and sign-in-step cookies follows COOKIE_SECURE; unset, it follows
ENVIRONMENT=production. The packaged app is production served over plain http on 127.0.0.1, where Safari may refuse
Secure cookies, so its keevah.env turns the flag off."""
import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from backend.config import Settings, settings
from backend.middleware.csrf import CSRFMiddleware
from backend.services import sign_in
from tests.conftest import login


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")


@pytest.fixture
def production_over_http(monkeypatch):
    """The packaged app: production, COOKIE_SECURE=false. Listed before `app`, which reads it when it is built."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "cookie_secure", False)


def _flags(response):
    headers = response.headers
    cookies = headers.get_list("set-cookie") if hasattr(headers, "get_list") else headers.getlist("set-cookie")
    return {c.split("=")[0]: "secure" in c.lower().replace(" ", "").split(";") for c in cookies}


def test_unset_cookie_secure_follows_the_environment(monkeypatch):
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert Settings(_env_file=None).cookie_secure is None
    assert Settings(_env_file=None).cookies_secure is True
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert Settings(_env_file=None).cookies_secure is False


def test_cookie_secure_overrides_the_environment(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    assert Settings(_env_file=None).cookies_secure is False
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    assert Settings(_env_file=None).cookies_secure is True


def test_production_by_default_sets_secure_on_every_cookie(production, app, admin):
    flags = _flags(login(TestClient(app, base_url="https://testserver"), admin.email))  # a Secure cookie needs https
    assert flags["access_token"] and flags["refresh_token"] and flags["csrf_token"]


def test_production_with_cookie_secure_false_sets_no_secure(production_over_http, app, admin):
    flags = _flags(login(TestClient(app), admin.email))
    assert set(flags) >= {"access_token", "refresh_token", "csrf_token"}
    assert not any(flags.values())


@pytest.mark.parametrize("cookie_secure, expected", [(None, True), (False, False)])
def test_the_sign_in_step_cookie_follows_the_same_rule(production, monkeypatch, cookie_secure, expected):
    monkeypatch.setattr(settings, "cookie_secure", cookie_secure)
    response = Response()
    sign_in.set_challenge_cookie(response, "token")
    assert list(_flags(response).values()) == [expected]


def test_csrf_still_works_with_secure_off(production, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", False)
    from backend.main import create_app

    app = create_app()  # the middleware takes its Secure flag from the same helper
    cookie = TestClient(app).get("/auth/me").headers.get_list("set-cookie")
    assert any(c.startswith("csrf_token=") and "secure" not in c.lower() for c in cookie)


def test_csrf_middleware_without_secure_still_checks_the_token():
    app = FastAPI()
    app.add_middleware(CSRFMiddleware, secure=False)

    @app.get("/page")
    def page():
        return {}

    @app.post("/action")
    def action():
        return {}

    client = TestClient(app)
    token = client.get("/page").cookies["csrf_token"]  # http: a Secure cookie would not be kept
    assert client.post("/action").status_code == 403
    assert client.post("/action", headers={"X-CSRF-Token": token}).status_code == 200

