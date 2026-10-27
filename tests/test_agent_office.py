"""Agent Office: a developer visualiser of local Claude Code runs.

Its live feed is for a signed-in super admin only, is never readable cross-site, and the whole feature is
switched off in production. The pages themselves are public: they hold no data, and everything they show
comes from the protected feed.

Every test points the developer paths (the repo, ~/.claude, the page file) at its own folder, so the real
session logs and repository are never read.
"""
import json
import os
from types import SimpleNamespace

import pytest

from backend.config import Settings
from backend.middleware import security_headers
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
# Every route the router has, so a route added later is covered too (the asset route gets a file name).
API_ROUTES = tuple(route.path.replace("{asset_name}", "cyberpunk.jpg") for route in agent_office.router.routes)
PAGES = ("/office", "/agent-office")
REAL_GIT = agent_office._git
EMPTY_FEED = {"connected": False, "session": None, "subagents": [], "recentEvents": [],
              "git": {"branch": "", "recentCommits": []}, "metrics": {"totalToolCalls": 0, "activeSubagents": 0}}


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
    monkeypatch.setattr(agent_office, "BRAIN_DIR", tmp_path / "brain")
    git = FakeGit()
    monkeypatch.setattr(agent_office, "_git", git)
    # Each test starts with nothing cached, and a clock of its own.
    clock = [1000.0]
    monkeypatch.setattr(agent_office, "_clock", lambda: clock[0])
    monkeypatch.setattr(agent_office, "_live_cache", {})
    monkeypatch.setattr(agent_office, "_page_cache", {})
    return SimpleNamespace(repo=repo, home=home, tmp=tmp_path, git=git, clock=clock)


class FakeGit:
    """Stands in for `git -C <repo> ...`; records each call."""

    def __init__(self, branch="feat/office", log=f"c0ffee1|Add the office <img src=x onerror=alert(1)> {FAKE_TOKEN}"):
        self.branch, self.log, self.calls = branch, log, []

    def __call__(self, *args):
        self.calls.append(args)
        return {"rev-parse": self.branch, "log": self.log}.get(args[0], "")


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
        _tool_use("Bash", command="ls", description=f"List the files for {FAKE_TOKEN}"),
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
    routes = agent_office.router.routes
    assert {LIVE, "/api/agent-office/ui", "/api/agent-office/visualizer"} <= {r.path for r in routes}
    for route in routes:
        path = route.path.replace("{asset_name}", "cyberpunk.jpg")
        assert "{" not in path, f"give {route.path} a sample value here"
        for method in route.methods:
            assert client.request(method, path).status_code == 401, (method, path)
            assert admin_client.request(method, path).status_code == 403, (method, path)
            assert viewer_client.request(method, path).status_code == 403, (method, path)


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
        *(super_admin_client.get(path, headers=origin) for path in (*PAGES, *API_ROUTES) if path != LIVE),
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


# ------------------------------------------------------------------ High: never raw command text

def _live(super_admin_client):
    resp = super_admin_client.get(LIVE)
    assert resp.status_code == 200
    return resp


def test_a_command_without_a_description_is_a_fixed_label(super_admin_client, office):
    write_session(office, main=[_tool_use("Bash", command=f"curl -u admin:{FAKE_TOKEN} https://x.example")])
    resp = _live(super_admin_client)
    assert FAKE_TOKEN not in resp.text and "curl" not in resp.text
    assert resp.json()["recentEvents"] == [{
        "source": "Claude Orchestrator", "tool": "Bash", "detail": "Running a command",
        "timestamp": "2026-10-27T09:15:00.000Z",
    }]


def test_no_secret_reaches_the_feed(super_admin_client, office):
    """The token sits in command lines, a description, prompts, a completion summary, file paths and a commit
    message. None of it comes back, nor the session id, the process id, or a subagent's own id."""
    write_session(office)
    text = _live(super_admin_client).text
    for leaked in (FAKE_TOKEN, "ghp_", SESSION_ID, str(SESSION_PID), "a1b2c3d4e5f60718", "f00dfeedbeef0042",
                   "curl", "API_KEY", "deploy.sh", "You are Felix", "unusual", "echo", "/Users/dev", "/srv/"):
        assert leaked not in text, leaked


def test_the_feed_returns_exactly_these_fields(super_admin_client, office):
    write_session(office)
    body = _live(super_admin_client).json()
    assert body.keys() == {"connected", "session", "subagents", "recentEvents", "git", "metrics"}
    assert body["connected"] is True
    assert body["session"] == {"is_working": True, "model": "claude-opus-5-5"}  # no session id, no process id
    assert body["metrics"] == {"totalToolCalls": 6, "activeSubagents": 2}
    assert body["git"] == {"branch": "feat/office",
                           "recentCommits": [{"hash": "c0ffee1", "message": "Add the office img src=x onerror=alert(1) …"}]}

    assert [(e["source"], e["tool"], e["detail"]) for e in body["recentEvents"]] == [
        ("Claude Orchestrator", "Bash", "Running a command"),
        ("Claude Orchestrator", "Bash", "Deploy the build"),
        ("Claude Orchestrator", "Bash", "List the files for …"),
        ("Claude Orchestrator", "Read", "Read notes.md"),
        ("Claude Orchestrator", "Agent", "Fix the login page"),
        ("Claude Orchestrator", "Grep", "Grep"),
        ("Subagent Notice", "TaskComplete", "A background task finished"),
    ]
    for event in body["recentEvents"]:
        assert event.keys() == {"source", "tool", "detail", "timestamp"}

    subs = {s["name"]: s for s in body["subagents"]}
    for sub in body["subagents"]:
        assert sub.keys() == {"id", "name", "role", "task", "status", "is_working", "recently_completed",
                              "is_part_timer", "lastTool", "toolCount", "files", "age_seconds"}
        assert len(sub["id"]) == 12 and int(sub["id"], 16) >= 0  # opaque, stable, not the log's own id
    felix = subs["Felix"]  # no description: named and labelled from the prompt, which itself never comes back
    assert (felix["role"], felix["task"]) == ("Backend & Telephony Core", "Working on assigned subtask...")
    assert (felix["lastTool"], felix["toolCount"], felix["files"]) == ("Edit", 2, ["agent_office.py"])
    assert (felix["status"], felix["is_working"], felix["is_part_timer"]) == ("active", True, False)
    [other] = [s for s in body["subagents"] if s["name"] != "Felix"]
    assert other["is_part_timer"] is True
    assert (other["role"], other["task"]) == ("Part-Timer (Write the release notes)", "Write the release notes")
    assert (other["lastTool"], other["files"]) == ("Write", ["report.md"])
    assert _live(super_admin_client).json()["subagents"] == body["subagents"]  # ids are stable between polls


def test_labels_cannot_carry_markup(super_admin_client, office):
    """Defence in depth for the page's innerHTML sinks: no angle brackets or control characters in any label."""
    write_session(office, main=[
        _tool_use("Agent", description="<img src=x onerror=alert(1)>Fix\x00 it"),
        {**_tool_use("Edit", file_path="/tmp/<svg onload=alert(1)>.py"), "timestamp": "<script>alert(1)</script>"},
    ], subagents=[("0123456789abcdef", [_tool_use("<b>Bash</b>", command="ls")],
                   {"description": "<script>alert(1)</script> Tidy up"})])
    body = _live(super_admin_client).json()
    assert "<" not in json.dumps(body) and ">" not in json.dumps(body) and "\\u0000" not in json.dumps(body)
    assert [e["detail"] for e in body["recentEvents"]] == ["img src=x onerror=alert(1) Fix it",
                                                          "Edit svg onload=alert(1) .py"]
    assert body["recentEvents"][1]["timestamp"] == ""
    assert body["subagents"][0]["task"] == "script alert(1) /script Tidy up"


# ------------------------------------------------------------------ labels: tricky inputs (review round 1)

AWS_STYLE_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # AWS's documented example key, not a real one
SECRET_LIKE = [
    AWS_STYLE_SECRET,
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlMTIz",  # a JWT: dots inside
    "dGhpcyBpcyBhIGZha2Ugc2VjcmV0IHZhbHVl+/==",  # base64 with + / and = padding
    "AbCdEfGhIjKlMnOpQrStUvWxYzAbCdEfGh",  # 34 letters, mixed case, no digit
    "ghp_FAKE0token1for2tests3only4abcdef",
]


@pytest.mark.parametrize("secret", SECRET_LIKE)
def test_a_key_like_run_is_hidden(secret):
    label = agent_office._label(f"Use {secret} now", 80)
    assert label == "Use … now"


@pytest.mark.parametrize(("raw", "shown"), [
    ("Sign in with pw=Sup3rS3cret!", "Sign in with pw=…"),
    ("PASSWORD=\"correct horse battery staple\" ./run", "PASSWORD=… ./run"),
    ("pass='a b c' then", "pass=… then"),
    ("api_key = 12345 rest", "api_key = … rest"),
    ("--token=abc next", "--token=… next"),
    ("AWS_SECRET_ACCESS_KEY=abc", "AWS_SECRET_ACCESS_KEY=…"),
    ("Secret=x&user=y", "Secret=…"),
])
def test_a_secret_looking_pair_is_hidden(raw, shown):
    assert agent_office._label(raw, 80) == shown


@pytest.mark.parametrize("text", [
    "Run the tests", "Edit agent_office.py", "Read README.md", "test_agent_office_security.py",
    "keyboard=us", "monkey=1", "passport=ok", "src=x", "AgentOfficeSecurityReview", "Release v1.2.3",
    "backend/routers/agent_office.py", "2026-10-27 09:15",
])
def test_ordinary_text_is_kept(text):
    assert agent_office._label(text, 80) == text


def test_a_cap_never_reveals_part_of_a_key():
    label = agent_office._label("x" * 30 + " " + AWS_STYLE_SECRET, 40)
    assert label == "x" * 30 + " …"
    assert not any(part in label for part in ("wJal", "K7MD", "bPxR"))


def test_quotes_and_ampersands_are_stripped_as_well_as_angle_brackets():
    """A second line of defence for attribute contexts: no quote of any kind, no & to start an entity."""
    label = agent_office._label("""Say "hi" & 'bye' `now` <b>x</b>""", 80)
    assert label == "Say hi bye now b x /b"
    assert not set(label) & set("\"'`&<>")


def test_secrets_in_the_feed_are_hidden(super_admin_client, office):
    write_session(office, main=[
        _tool_use("Bash", command="ls", description="Sign in with pw=Sup3rS3cret!"),
        _tool_use("Agent", description=f"Rotate {AWS_STYLE_SECRET}"),
    ])
    resp = _live(super_admin_client)
    assert "Sup3rS3cret" not in resp.text and "wJalr" not in resp.text
    assert [e["detail"] for e in resp.json()["recentEvents"]] == ["Sign in with pw=…", "Rotate …"]


# ------------------------------------------------------------------ Medium: the pages' security policy

OFFICE_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)
DASHBOARD_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def test_the_office_pages_have_a_narrow_policy(client, super_admin_client):
    """One exact script URL (not the whole www.gstatic.com host), and same-origin fetches only: no localhost
    wildcards that would let the page reach other local services."""
    for path in PAGES:
        assert client.get(path).headers["Content-Security-Policy"] == OFFICE_CSP, path
    for path in ("/api/agent-office/ui", "/api/agent-office/visualizer"):
        assert super_admin_client.get(path).headers["Content-Security-Policy"] == OFFICE_CSP, path


def test_everything_else_keeps_the_dashboard_policy(client, super_admin_client):
    """The relaxed policy covers only the office's HTML pages: not its JSON feed, not the dashboard."""
    assert security_headers.CSP == DASHBOARD_CSP
    for path in ("/", "/login", "/auth/me", "/officex", "/office/x", LIVE, "/api/agent-office/assets/x.jpg"):
        assert client.get(path).headers["Content-Security-Policy"] == DASHBOARD_CSP, path
    assert super_admin_client.get(LIVE).headers["Content-Security-Policy"] == DASHBOARD_CSP


# ------------------------------------------------------------------ Low: cost and rate

def test_the_feed_is_worked_out_at_most_once_per_window(super_admin_client, office):
    """The page polls every 2.5 s: git and the logs are read at most once in any 2 s, however many ask."""
    write_session(office, main=[_tool_use("Bash", command="ls", description="First")])
    first = _live(super_admin_client).json()
    git_calls = len(office.git.calls)
    assert git_calls > 0

    write_session(office, main=[_tool_use("Bash", command="ls", description="First"),
                                _tool_use("Bash", command="ls", description="Second")])
    office.clock[0] += 1.9
    assert _live(super_admin_client).json() == first  # still the cached answer
    assert len(office.git.calls) == git_calls  # git wasn't asked again

    office.clock[0] += 0.2  # 2.1 s after the first
    later = _live(super_admin_client).json()
    assert [e["detail"] for e in later["recentEvents"]] == ["First", "Second"]
    assert len(office.git.calls) == 2 * git_calls


def test_the_feed_is_rate_limited(super_admin_client):
    limit = int(agent_office.LIVE_LIMIT.split("/")[0])
    assert limit >= 48  # two tabs polling every 2.5 s still fit
    codes = [super_admin_client.get(LIVE).status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit
    assert codes[-1] == 429


def test_the_page_file_is_read_again_only_when_it_changes(client, office):
    page = office.repo / "agent-office.html"
    assert client.get("/office").text == PAGE_HTML
    before = page.stat()
    changed = PAGE_HTML.replace("Office", "Desk01")
    page.write_text(changed)  # same size; the modification time is put back, so it looks unchanged
    os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert client.get("/office").text == PAGE_HTML  # served from memory: the file wasn't read again
    os.utime(page, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert client.get("/office").text == changed
    assert client.get("/agent-office").text == changed


# ------------------------------------------------------------------ Low: hard-coded developer paths

def test_missing_developer_paths_give_an_empty_feed(super_admin_client, office, monkeypatch):
    """On a computer without the developer's folders: an empty, well-formed feed, never an error."""
    missing = office.tmp / "not-here"
    monkeypatch.setattr(agent_office, "REPO_PATH", missing / "repo")
    monkeypatch.setattr(agent_office, "CLAUDE_HOME", missing / "claude")
    monkeypatch.setattr(agent_office, "PROJECTS_DIR", missing / "claude" / "projects")
    monkeypatch.setattr(agent_office, "_git", REAL_GIT)  # the real git, asked about a folder that isn't there
    resp = super_admin_client.get(LIVE)
    assert resp.status_code == 200
    assert resp.json() == EMPTY_FEED


def test_a_project_folder_without_logs_is_an_empty_feed(super_admin_client, office):
    (office.home / "projects" / str(office.repo).replace("/", "-")).mkdir(parents=True)
    office.git.branch, office.git.log = "", ""  # git answers, but with nothing
    assert _live(super_admin_client).json() == EMPTY_FEED


def test_malformed_log_lines_are_skipped(super_admin_client, office):
    project = write_session(office, main=[], subagents=[])
    (project / f"{SESSION_ID}.jsonl").write_text("\n".join([
        "not json", "[1, 2]", '"text"', "null",
        json.dumps({"type": "assistant", "message": "a string"}),
        json.dumps({"type": "assistant", "message": {"content": "a string"}}),
        json.dumps({"type": "assistant", "message": {"content": [1, {"type": "tool_use", "name": "Bash", "input": "x"}]}}),
        json.dumps({"type": "queue-operation", "operation": "enqueue", "content": None}),
        json.dumps(_tool_use("Read", file_path="/a/b/kept.py")),
    ]))
    (office.home / "sessions" / "2.json").write_text("[]")
    subs = project / SESSION_ID / "subagents"
    subs.mkdir(parents=True)
    (subs / "agent-0badc0de00000001.jsonl").write_text('not json\n{"type": "user", "message": "x"}\n')
    (subs / "agent-0badc0de00000001.meta.json").write_text('["not", "an", "object"]')
    body = _live(super_admin_client).json()
    assert [e["detail"] for e in body["recentEvents"]] == ["Running a command", "Read kept.py"]
    assert [s["task"] for s in body["subagents"]] == ["Working on assigned subtask..."]


def test_a_missing_page_or_asset_is_a_plain_404(client, super_admin_client, office):
    (office.repo / "agent-office.html").unlink()
    for path in PAGES:
        assert client.get(path).status_code == 404, path
    assert super_admin_client.get("/api/agent-office/ui").status_code == 404
    assert super_admin_client.get("/api/agent-office/assets/cyberpunk.jpg").status_code == 404
    assert super_admin_client.get("/api/agent-office/assets/..").status_code == 404  # a folder is not an asset


def test_a_subagent_log_is_read_only_from_its_tail(super_admin_client, office):
    """Like the main log: only the last MAIN_LOG_TAIL_BYTES of a subagent log is read, however long it grows."""
    filler = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x" * 1000}]}}
    records = [_tool_use("Edit", file_path="/a/early.py")]
    records += [filler] * (agent_office.MAIN_LOG_TAIL_BYTES // 1000 + 10)  # pushes "early" out of the tail
    records += [_tool_use("Edit", file_path="/a/late.py")]
    write_session(office, main=[], subagents=[("0123456789abcdef", records, {"description": "Long run"})])
    [sub] = _live(super_admin_client).json()["subagents"]
    assert (sub["files"], sub["toolCount"], sub["lastTool"]) == (["late.py"], 1, "Edit")


def test_a_page_file_that_isnt_utf8_is_a_plain_404(client, super_admin_client, office):
    (office.repo / "agent-office.html").write_bytes(b"<html>\xff\xfe\xfa not utf-8</html>")
    for path in PAGES:
        assert client.get(path).status_code == 404, path
    assert super_admin_client.get("/api/agent-office/ui").status_code == 404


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
