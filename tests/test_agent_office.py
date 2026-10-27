"""Agent Office: a developer visualiser of local Claude Code runs.

Its live feed is for a signed-in super admin only, is never readable cross-site, and the whole feature is
switched off in production. The pages themselves are public: they hold no data, and everything they show
comes from the protected feed.

Every test points the developer paths (the repo, ~/.claude, the page file) at its own folder, so the real
session logs and repository are never read.
"""
import json
from types import SimpleNamespace

import pytest

from backend.config import Settings
from backend.routers import agent_office
from backend.routers.agent_office import (
    clean_role_title,
    detect_persona_candidate,
    generate_friendly_name,
)

FAKE_TOKEN = "ghp_FAKE0token1for2tests3only4abcdef"  # not a real credential: it must never reach a response
PAGE_HTML = "<!doctype html><html><head><title>Office</title></head><body><canvas></canvas></body></html>"
SESSION_ID = "5e55f00d-0000-4000-8000-00000000c0de"
SESSION_PID = 987654

LIVE = "/api/agent-office/live"
API_ROUTES = (LIVE, "/api/agent-office/ui", "/api/agent-office/visualizer", "/api/agent-office/assets/cyberpunk.jpg")
PAGES = ("/office", "/agent-office")


@pytest.fixture(autouse=True)
def office(tmp_path, monkeypatch):
    """The developer paths point into this test's folder; a page file is in place, no session logs yet."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "agent-office.html").write_text(PAGE_HTML)
    home = tmp_path / "claude-home"
    monkeypatch.setattr(agent_office, "REPO_PATH", repo)
    monkeypatch.setattr(agent_office, "CLAUDE_HOME", home)
    monkeypatch.setattr(agent_office, "PROJECTS_DIR", home / "projects")
    monkeypatch.setattr(agent_office, "BRAIN_DIR", tmp_path / "brain", raising=False)
    return SimpleNamespace(repo=repo, home=home, tmp=tmp_path)


def _jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def _tool_use(name, **tool_input):
    return {"type": "assistant", "timestamp": "2026-10-27T09:15:00.000Z",
            "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]}}


def write_session(office, *, main=None, subagents=None):
    """A Claude Code run of this repo: the main log, its session record, and subagent logs.

    The fake token is planted everywhere a secret could plausibly sit: command lines, prompts, completion
    summaries, file paths, descriptions.
    """
    project = office.home / "projects" / str(office.repo).replace("/", "-")
    _jsonl(project / f"{SESSION_ID}.jsonl", main if main is not None else [
        _tool_use("Bash", command=f"curl -H 'Authorization: Bearer {FAKE_TOKEN}' https://api.example"),
        _tool_use("Bash", command=f"export API_KEY={FAKE_TOKEN} && ./deploy.sh", description="Deploy the build"),
        _tool_use("Read", file_path=f"/Users/dev/{FAKE_TOKEN}/notes.md"),
        _tool_use("Agent", description="Fix the login page", prompt=f"You are Ava. The key is {FAKE_TOKEN}."),
        _tool_use("Grep", pattern=FAKE_TOKEN),
        {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-10-27T09:16:00.000Z",
         "content": f"<task-notification><summary>Background command \"echo {FAKE_TOKEN}\" completed"
                    f"</summary></task-notification>"},
    ])
    sessions = office.home / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / "1.json").write_text(json.dumps(
        {"cwd": str(office.repo), "sessionId": SESSION_ID, "status": "busy", "pid": SESSION_PID}))

    subs = project / SESSION_ID / "subagents"
    for sub_id, records, meta in subagents if subagents is not None else [
        ("a1b2c3d4e5f60718", [
            {"type": "user", "message": {"content": f"You are Felix, the backend engineer. Token: {FAKE_TOKEN}\nMore."}},
            _tool_use("Bash", command=f"TOKEN={FAKE_TOKEN} pytest -q"),
            _tool_use("Edit", file_path=f"/srv/{FAKE_TOKEN}/backend/routers/agent_office.py"),
        ], None),
        ("f00dfeedbeef0042", [
            {"type": "user", "message": {"content": f"Do something unusual with {FAKE_TOKEN}"}},
            _tool_use("Write", file_path="/tmp/report.md"),
        ], {"description": "Write the release notes"}),
    ]:
        _jsonl(subs / f"agent-{sub_id}.jsonl", records)
        if meta is not None:
            (subs / f"agent-{sub_id}.meta.json").write_text(json.dumps(meta))
    return project


def _patch_production(monkeypatch):
    monkeypatch.setattr(Settings, "is_production", property(lambda self: True))


# ------------------------------------------------------------------ High: sign-in, cross-site, production

def test_the_live_feed_needs_a_signed_in_super_admin(client, admin_client, viewer_client, super_admin_client):
    assert client.get(LIVE).status_code == 401
    assert admin_client.get(LIVE).status_code == 403
    assert viewer_client.get(LIVE).status_code == 403
    resp = super_admin_client.get(LIVE)
    assert resp.status_code == 200
    assert {"session", "subagents", "recentEvents", "git", "metrics"} <= resp.json().keys()


def test_every_agent_office_api_route_is_super_admin_only(client, admin_client, viewer_client):
    for path in API_ROUTES:
        assert client.get(path).status_code == 401, path
        assert admin_client.get(path).status_code == 403, path
        assert viewer_client.get(path).status_code == 403, path


def test_a_super_admin_gets_the_api_pages(super_admin_client):
    for path in ("/api/agent-office/ui", "/api/agent-office/visualizer"):
        resp = super_admin_client.get(path)
        assert resp.status_code == 200 and resp.text == PAGE_HTML, path


def test_the_pages_stay_public_and_carry_no_live_data(client, office):
    """The page holds no secrets: the live state is never baked into it, so signed out it shows nothing."""
    write_session(office)
    for path in PAGES:
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert "text/html" in resp.headers["content-type"]
        assert resp.text == PAGE_HTML  # served as is: no injected state
        assert FAKE_TOKEN not in resp.text and SESSION_ID not in resp.text


def test_no_cross_site_reading(super_admin_client, office):
    write_session(office)
    origin = {"Origin": "https://evil.example"}
    responses = [
        super_admin_client.get(LIVE, headers=origin),
        super_admin_client.options(LIVE, headers={**origin, "Access-Control-Request-Method": "GET"}),
        *(super_admin_client.get(path, headers=origin) for path in (*PAGES, *API_ROUTES[1:])),
    ]
    for resp in responses:
        cors = [h for h in resp.headers if h.lower().startswith("access-control-")]
        assert cors == [], (resp.request.method, resp.request.url.path, cors)


def test_switched_off_in_production(client, super_admin_client, office, monkeypatch):
    """In production every agent-office route answers 404, as if it didn't exist, whoever asks."""
    write_session(office)
    _patch_production(monkeypatch)
    for who in (client, super_admin_client):
        for path in (*API_ROUTES, *PAGES):
            resp = who.get(path)
            assert resp.status_code == 404, path
            assert resp.json() == {"detail": "Not Found"}, path
            assert FAKE_TOKEN not in resp.text


# ------------------------------------------------------------------ name and role helpers

def test_persona_candidate_detection():
    assert detect_persona_candidate("Run vulnerability scan on login") == "Hunter"
    assert detect_persona_candidate("Write fastAPI backend endpoint") == "Felix"
    assert detect_persona_candidate("Refine CSS and Tailwind design tokens") == "Ava"
    assert detect_persona_candidate("Update CHANGELOG.md and docs") == "Archie"
    assert detect_persona_candidate("Run pytest QA test suite") == "Victor"
    assert detect_persona_candidate("Calculate monthly call tally and cdr billing") == "Tally"
    assert detect_persona_candidate("Some generic random task") is None


def test_friendly_name_and_role_cleaning():
    used = set()
    name1 = generate_friendly_name("abc123", "Write unit test suite", used)
    assert name1 == "Victor"
    assert "Victor" in used

    name2 = generate_friendly_name("def456", "Write another test suite", used)
    assert name2 != "Victor"  # Victor was used, so it falls back to a part-timer
    assert name2 in used

    role = clean_role_title("You are implementing Hourly Call Tally")
    assert role == "Hourly Call Tally"
