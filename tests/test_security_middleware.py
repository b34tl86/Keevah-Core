import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.middleware.csrf import CSRFMiddleware
from backend.middleware.rate_limit import attach_to_app, limiter
from backend.middleware.security_headers import SecurityHeadersMiddleware


@pytest.fixture
def csrf_client():
    app = FastAPI()
    app.add_middleware(CSRFMiddleware)

    @app.get("/page")
    def page():
        return {"ok": True}

    @app.post("/action")
    def action():
        return {"ok": True}

    @app.post("/internal/hook")
    def hook():
        return {"ok": True}

    return TestClient(app)


def test_get_sets_csrf_cookie(csrf_client):
    resp = csrf_client.get("/page")
    assert resp.cookies.get("csrf_token")
    assert "samesite=strict" in resp.headers["set-cookie"].lower()
    assert "httponly" not in resp.headers["set-cookie"].lower()


def test_post_without_csrf_header_returns_403(csrf_client):
    csrf_client.get("/page")
    assert csrf_client.post("/action").status_code == 403


def test_post_with_mismatched_csrf_header_returns_403(csrf_client):
    csrf_client.get("/page")
    assert csrf_client.post("/action", headers={"X-CSRF-Token": "forged"}).status_code == 403


def test_post_with_matching_csrf_header_passes(csrf_client):
    token = csrf_client.get("/page").cookies["csrf_token"]
    assert csrf_client.post("/action", headers={"X-CSRF-Token": token}).status_code == 200


def test_internal_routes_exempt_from_csrf(csrf_client):
    assert csrf_client.post("/internal/hook").status_code == 200


def test_rate_limit_returns_429_with_retry_after():
    app = FastAPI()
    attach_to_app(app)

    @app.post("/limited")
    @limiter.limit("2/minute")
    def limited(request: Request):
        return {"ok": True}

    client = TestClient(app)
    assert client.post("/limited").status_code == 200
    assert client.post("/limited").status_code == 200
    resp = client.post("/limited")
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


def test_security_headers_present():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/")
    def root():
        return {}

    headers = TestClient(app).get("/").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_csp_allows_only_same_origin_scripts(client):
    csp = client.get("/login").headers["Content-Security-Policy"]
    directives = dict(part.strip().split(" ", 1) for part in csp.split(";") if part.strip())
    assert directives["script-src"] == "'self'"  # no CDN, no inline scripts
    assert "cdn.tailwindcss.com" not in csp
    assert directives["object-src"] == "'none'"
    assert directives["frame-ancestors"] == "'none'"
