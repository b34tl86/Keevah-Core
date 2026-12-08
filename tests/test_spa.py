"""The React dashboard (frontend/dist) is served for client routes; API paths never fall through to it."""
import pytest

import backend.spa
from tests.conftest import SPA_INDEX, csrf_headers

CLIENT_ROUTES = ["/", "/login", "/call-logs", "/call-logs/123", "/users", "/settings", "/settings?tenant_id=3", "/tenants", "/nowhere"]


@pytest.mark.parametrize("path", CLIENT_ROUTES)
def test_client_routes_serve_index_html_without_redirect(client, path):
    resp = client.get(path, follow_redirects=False)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.text == SPA_INDEX
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/", "/users", "/tenants"])
def test_index_html_is_the_same_for_every_role(admin_client, viewer_client, path):
    # The shell holds no data; the API enforces roles and the SPA only decides what to show.
    assert admin_client.get(path).text == viewer_client.get(path).text == SPA_INDEX


def test_first_visit_gets_a_csrf_cookie(client):
    assert client.get("/").cookies.get("csrf_token")


def test_hashed_assets_are_cached_forever(client):
    resp = client.get("/assets/index-abc123.js")
    assert resp.status_code == 200
    assert "immutable" in resp.headers["cache-control"] and "max-age=31536000" in resp.headers["cache-control"]


def test_root_files_from_the_build_are_served_uncached(client):
    for path in ("/favicon.svg", "/theme-init.js"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/assets/missing.js", "/missing.js", "/robots.txt"])
def test_missing_files_are_404_not_index_html(client, path):
    resp = client.get(path)
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("path", ["/api/nope", "/api/call-logs/x/y", "/auth/nope", "/internal/nope", "/static/js/app.js"])
def test_unknown_api_paths_stay_json_404(client, path):
    resp = client.get(path, headers={"Accept": "text/html"})
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}


def test_unknown_api_writes_are_404(client):
    resp = client.post("/api/nope", json={}, headers=csrf_headers(client))
    assert resp.status_code == 404
    assert client.delete("/users", headers=csrf_headers(client)).status_code == 404


def test_known_api_routes_still_answer(client):
    assert client.get("/api/metrics").status_code == 401
    assert client.get("/auth/me").status_code == 401


@pytest.mark.parametrize("path", ["/..%2f..%2fbackend%2fmain.py", "/assets/..%2f..%2f..%2fbackend%2fmain.py", "/%2e%2e/%2e%2e/README.md"])
def test_path_traversal_never_leaves_the_build(client, path):
    resp = client.get(path)
    assert "create_app" not in resp.text and "Keevah" not in resp.text.split("<title>")[0]
    assert resp.status_code in (200, 404)
    if resp.status_code == 200:
        assert resp.text == SPA_INDEX


def test_missing_build_returns_a_clear_503(client, monkeypatch, tmp_path):
    monkeypatch.setattr(backend.spa, "DIST_DIR", tmp_path / "not-built")
    resp = client.get("/call-logs")
    assert resp.status_code == 503
    assert "npm run build" in resp.json()["detail"]
    assert client.get("/assets/index-abc123.js").status_code == 404


def test_web_app_manifest_is_served_as_a_manifest(client):
    resp = client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/manifest+json")
    assert resp.headers["cache-control"] == "no-cache"
