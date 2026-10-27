"""Agent Office live telemetry router: a developer visualiser of local Claude Code runs.

Reads the session logs, subagents and tool calls of local Claude Code runs and gives the virtual office
a summary of them. It is a developer tool:
- every /api/agent-office route is for a signed-in super admin only;
- nothing is readable cross-site (no CORS headers);
- in production every route, the pages included, answers 404 as if it didn't exist.
The /office and /agent-office pages (registered in main.py) stay public: they hold no data, and everything
they show comes from the protected /live feed.

The feed sends labels, never raw text from the logs: no command lines, prompts, completion summaries, full
paths, session id or process id. Every free-text field goes through _label (no markup characters, most
key-like text and secret-looking name=value pairs hidden, capped). Exactly what each field holds is listed
on build_live_state.
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, HTMLResponse

from backend.config import settings
from backend.dependencies import SUPER_ADMIN_ONLY, require_role
from backend.middleware.rate_limit import limiter


def hidden_in_production() -> None:
    """The whole feature is off in production: answer exactly like a path that doesn't exist."""
    if settings.is_production:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


# Order matters: in production the 404 comes first, so a signed-out visitor can't tell the routes exist.
router = APIRouter(
    prefix="/api/agent-office",
    tags=["agent-office"],
    dependencies=[Depends(hidden_in_production), Depends(require_role(SUPER_ADMIN_ONLY))],
)

# Developer paths. Any of them may be missing: the feed is then empty, never an error.
CLAUDE_HOME = Path.home() / ".claude"
PROJECTS_DIR = CLAUDE_HOME / "projects"
REPO_PATH = Path("/Users/techadmin/Documents/Project/Keevah")
BRAIN_DIR = Path("/Users/techadmin/.gemini/antigravity/brain/9cfaa546-f1eb-4c46-bc19-a7a908fd25ea")

PART_TIMER_NAMES = [
    "Kai", "Finn", "Elena", "Alex", "Maya", "Devon", "Sam", "Zara", "Leo",
    "Nico", "Chloe", "Toby", "Rory", "Iris", "Milo", "Tara",
]

MODEL_NAME = "claude-opus-5-5"
COMMAND_LABEL = "Running a command"  # a Bash call without a description: the command line never leaves
SUBAGENT_LABEL = "Dispatched subagent"
FINISHED_LABEL = "A background task finished"  # completion summaries can quote a command line
DEFAULT_TASK = "Working on assigned subtask..."
GENERIC_ROLE = "Contractor"
MAIN_LOG_TAIL_BYTES = 262144  # 256 KB
SUBAGENT_LOG_TAIL_BYTES = MAIN_LOG_TAIL_BYTES  # the same cap: a long subagent log is never read whole
RECENT_EVENTS = 15  # the page shows the last 15
SUBAGENT_LOGS = 20
GIT_TIMEOUT_SECONDS = 3
LIVE_LIMIT = "60/minute"  # per address: the page polls every 2.5 s (24 a minute), so two tabs fit
LIVE_CACHE_SECONDS = 2.0  # under the page's 2.5 s poll: git and the logs are read at most once per window

_clock = time.monotonic
_live_lock = threading.Lock()
_live_cache: dict[str, Any] = {}  # "at": when it was worked out, "state": the feed
_page_cache: dict[Path, tuple[int, str]] = {}  # page file -> (modification time in ns, its text)

_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f<>\"'`&]")
_LONG_RUN = re.compile(r"[A-Za-z0-9_\-+/=.]{20,}")
# name=value where the name has pw, pwd, pass, passwd, password, secret, token, key or apikey as one of its
# _ or - separated parts (pw, API_KEY, AWS_SECRET_ACCESS_KEY, --token; not keyboard, monkey or passport).
_SECRET_PAIR = re.compile(
    r"\b((?:[a-z0-9]+[_-])*(?:pw|pwd|pass|passwd|password|secret|token|key|apikey)(?:[_-][a-z0-9]+)*)"
    r"(\s*=\s*)(\"[^\"]*\"|'[^']*'|\S+)",
    re.IGNORECASE,
)
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})?")
_COMMIT_HASH = re.compile(r"[0-9a-f]{4,40}")
_SUMMARY = re.compile(r"<summary>.*?</summary>")


def _hide_token(match: re.Match[str]) -> str:
    run = match.group()
    has_digit = any(c.isdigit() for c in run)
    has_letter = any(c.isalpha() for c in run)
    mixed_case = any(c.islower() for c in run) and any(c.isupper() for c in run)
    looks_like_a_key = (has_digit and has_letter) or (len(run) >= 32 and mixed_case)
    return "…" if looks_like_a_key else run


def _label(value: object, limit: int) -> str:
    """Short display text from a log field. In this order:

    1. the value of a secret-looking name=value pair (see _SECRET_PAIR; quoted values whole) becomes "…";
    2. control characters, < > " ' ` and & become spaces (the page puts some fields into innerHTML), and
       whitespace is collapsed;
    3. a run of 20+ letters, digits and _ - + / = . becomes "…" when it holds both a letter and a digit,
       or is 32+ long with both upper and lower case (most keys, tokens, JWTs, base64, ids);
    4. the result is capped at `limit`. Hiding comes first, so a cut can't reveal part of a hidden run.
    This is a heuristic: a short secret with no recognisable name, or a long one of a single case and
    no digit, is not caught. What the feed sends is chosen to keep such text out in the first place.
    """
    if not isinstance(value, str):
        return ""
    text = _SECRET_PAIR.sub(lambda m: f"{m.group(1)}{m.group(2)}…", value)
    text = " ".join(_UNSAFE_CHARS.sub(" ", text).split())
    return _LONG_RUN.sub(_hide_token, text)[:limit].rstrip()


def _timestamp(value: object) -> str:
    return value if isinstance(value, str) and _TIMESTAMP.fullmatch(value) else ""


def _file_name(path: object) -> str:
    """Only the last part of a path: the folders, which can name people or secrets, never leave."""
    return _label(Path(path).name, 48) if isinstance(path, str) and path else ""


def _opaque_id(raw_id: str) -> str:
    """A stable stand-in for a subagent's log id: the page tells agents apart by it, the real id stays here."""
    return hashlib.sha256(raw_id.encode()).hexdigest()[:12]


def detect_persona_candidate(task: str) -> str | None:
    """Detect if task belongs to one of the dedicated core specialists."""
    t_lower = task.lower()
    if re.search(r"\b(hunter|soc)\b", t_lower) or any(k in t_lower for k in ("vulnerab", "pentest", "hacker", "injection", "idor", "bola", "xss", "cve", "threat")):
        return "Hunter"
    if re.search(r"\b(felix|ci|sip|pjsip)\b", t_lower) or any(k in t_lower for k in ("fastapi", "backend", "endpoint", "sqlalchemy", "telephony", "asterisk", "package")):
        return "Felix"
    if re.search(r"\b(ava|ui|ux)\b", t_lower) or any(k in t_lower for k in ("frontend", "css", "tailwind", "design", "figma", "styling", "gui", "screen")):
        return "Ava"
    if re.search(r"\b(archie)\b", t_lower) or any(k in t_lower for k in ("doc", "changelog", "chronicl", "readme", "spec", "wiki", "memory", "review launch")):
        return "Archie"
    if re.search(r"\b(victor|qa)\b", t_lower) or any(k in t_lower for k in ("correctness", "fuzz", "pytest", "test", "verif")):
        return "Victor"
    if re.search(r"\b(tally)\b", t_lower) or any(k in t_lower for k in ("call_tally", "telecom", "billing", "cdr", "trunk")):
        return "Tally"
    return None


def generate_friendly_name(sub_id: str, task: str, used_names: set[str]) -> str:
    """Assign to a dedicated core specialist or assign a distinct part-timer contractor name."""
    candidate = detect_persona_candidate(task)
    if candidate and candidate not in used_names:
        used_names.add(candidate)
        return candidate

    # Dynamic part-timer agent deterministic fallback
    base_idx = sum(ord(c) for c in sub_id) % len(PART_TIMER_NAMES)
    for offset in range(len(PART_TIMER_NAMES)):
        name = PART_TIMER_NAMES[(base_idx + offset) % len(PART_TIMER_NAMES)]
        if name not in used_names:
            used_names.add(name)
            return name

    return f"Engineer {sub_id[:4].upper()}"


def clean_role_title(task: str, *, free_text: bool = False) -> str:
    """A short role label: one of a fixed set when the text names one.

    Otherwise the text itself, shortened, but only when `free_text` is set: for a subagent's own short
    description. A prompt never becomes a label; it gets GENERIC_ROLE.
    """
    t = task.strip()
    t_lower = t.lower()
    if "hunter" in t_lower or "security" in t_lower or "vulnerab" in t_lower or "pentest" in t_lower or "hacker" in t_lower:
        return "Security & Pentest Auditor"
    if "felix" in t_lower or "backend" in t_lower or "telephony" in t_lower or "database" in t_lower:
        return "Backend & Telephony Core"
    if "ava" in t_lower or "designer" in t_lower or "ui" in t_lower or "ux" in t_lower:
        return "Frontend Designer & UI/UX"
    if "victor" in t_lower or "qa" in t_lower or "safety" in t_lower:
        return "Bug & Safety QA Auditor"
    if "archie" in t_lower or any(k in t_lower for k in ("doc", "changelog", "chronicl", "readme", "wiki", "memory")):
        return "Lead Code Chronicler & Docs"
    if "review" in t_lower or "audit" in t_lower or "adherence" in t_lower:
        return "Code & Architecture Reviewer"
    if "hourly call tally" in t_lower:
        return "Hourly Call Tally"
    if "account-security" in t_lower or "loginpage" in t_lower:
        return "Account Security UI"
    if "full-stack" in t_lower or "fastapi" in t_lower:
        return "Full-Stack Backend"
    if "simplicity" in t_lower or "dry" in t_lower:
        return "Simplicity Reviewer"
    if "two-step" in t_lower or "sign-in" in t_lower:
        return "Authentication Flows"
    if "my account" in t_lower or "password section" in t_lower:
        return "Account Dashboard"
    if not free_text:
        return GENERIC_ROLE

    for prefix in ("You are implementing ", "You are a ", "Build ", "Tidy ", "Review "):
        t = t.removeprefix(prefix)
    return _label(t, 34).rstrip("., ") or GENERIC_ROLE


def find_project_dir() -> Path | None:
    """Find the Claude project folder matching this repo."""
    if not PROJECTS_DIR.is_dir():
        return None
    # Claude formats paths by replacing '/' with '-'
    target = PROJECTS_DIR / str(REPO_PATH).replace("/", "-")
    if target.is_dir():
        return target
    # Fallback to any folder containing Keevah
    matches = [p for p in PROJECTS_DIR.glob("*Keevah*") if p.is_dir()]
    return matches[0] if matches else None


def _git(*args: str) -> str:
    """`git -C REPO_PATH <args>`: a fixed argument list, no shell, and a time limit."""
    return subprocess.check_output(
        ["git", "-C", str(REPO_PATH), *args],
        text=True, errors="replace", stderr=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS,
    ).strip()


def get_git_info() -> dict[str, Any]:
    """The branch, and the latest commit's short hash and subject: all the page shows."""
    info: dict[str, Any] = {"branch": "", "recentCommits": []}
    try:
        info["branch"] = _label(_git("rev-parse", "--abbrev-ref", "HEAD"), 60)
        latest = _git("log", "-n", "1", "--pretty=format:%h|%s")
    except (OSError, subprocess.SubprocessError):  # no git, no repository, no commits yet, or too slow
        return info
    commit_hash, _, subject = latest.partition("|")
    if _COMMIT_HASH.fullmatch(commit_hash):
        info["recentCommits"].append({"hash": commit_hash, "message": _label(subject, 72)})
    return info


def _mtime(path: str | Path) -> float:
    """A file's modification time, or 0 if it has gone (a run can remove a log while we read)."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _newest_first(pattern: Path) -> list[str]:
    return sorted(glob.glob(str(pattern)), key=_mtime, reverse=True)


def _read_lines(path: str | Path, tail_bytes: int | None = None) -> list[bytes]:
    """A log's lines (only the last `tail_bytes` of it, if given), or none if it can't be read."""
    try:
        with open(path, "rb") as f:
            start = 0
            if tail_bytes is not None:
                start = max(0, f.seek(0, os.SEEK_END) - tail_bytes)
                f.seek(start)
            lines = f.readlines()
    except OSError:
        return []
    return lines[1:] if start > 0 else lines  # a tail starts part-way through a line


def _json_records(lines: Iterable[bytes]) -> Iterator[dict[str, Any]]:
    """The JSON objects in a log, skipping lines that aren't one."""
    for raw in lines:
        try:
            record = json.loads(raw.decode("utf-8", errors="ignore"))
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def _read_json_object(path: str | Path) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _tool_uses(record: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """(tool name, tool input) for each tool call in an assistant record; items of the wrong shape are skipped."""
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return
    for item in content:
        if isinstance(item, dict) and item.get("type") == "tool_use":
            name, tool_input = item.get("name"), item.get("input")
            yield (name if isinstance(name, str) else ""), (tool_input if isinstance(tool_input, dict) else {})


def _event_detail(name: str, tool_input: dict[str, Any]) -> str:
    """What a tool call did, as the feed tells it: never the command line, a search pattern, a prompt or a path."""
    if name == "Bash":
        return _label(tool_input.get("description"), 80) or COMMAND_LABEL
    if name in ("Read", "Edit", "Write"):
        file_name = _file_name(tool_input.get("file_path"))
        return f"{name} {file_name}" if file_name else name
    if name == "Agent":
        return _label(tool_input.get("description"), 80) or SUBAGENT_LABEL
    return _label(name, 40)


def _session_is_busy(session_id: str) -> bool:
    """Whether Claude Code's own record of this run (~/.claude/sessions) says it is working."""
    for path in _newest_first(CLAUDE_HOME / "sessions" / "*.json"):
        record = _read_json_object(path)
        cwd = record.get("cwd")
        if (isinstance(cwd, str) and str(REPO_PATH) in cwd) or record.get("sessionId") == session_id:
            return record.get("status") == "busy"
    return False


def _main_log_events(log_path: str) -> tuple[list[dict[str, Any]], int]:
    """The orchestrator's recent tool calls and finished background tasks, and how many tool calls in all."""
    events: list[dict[str, Any]] = []
    tool_count = 0
    for record in _json_records(_read_lines(log_path, MAIN_LOG_TAIL_BYTES)):
        timestamp = _timestamp(record.get("timestamp"))
        if record.get("type") == "assistant":
            for name, tool_input in _tool_uses(record):
                tool_count += 1
                events.append({"source": "Claude Orchestrator", "tool": _label(name, 40),
                               "detail": _event_detail(name, tool_input), "timestamp": timestamp})
        elif (record.get("type") == "queue-operation" and record.get("operation") == "enqueue"
              and _SUMMARY.search(str(record.get("content", "")))):
            events.append({"source": "Subagent Notice", "tool": "TaskComplete", "detail": FINISHED_LABEL,
                           "timestamp": timestamp})
    return events, tool_count


def _subagent(log_path: str, now: float) -> tuple[dict[str, Any], str] | None:
    """One subagent's summary and the text its name and role are picked from (which never leaves), or None
    when it finished more than 20 minutes ago. Only the log's last SUBAGENT_LOG_TAIL_BYTES are read: for a
    longer log the tool count and file names cover that tail, and the first prompt line may be out of reach
    (the name and role then come from the description alone)."""
    age_seconds = now - _mtime(log_path)
    description = _label(_read_json_object(Path(log_path).with_suffix(".meta.json")).get("description"), 60)
    first_prompt_line = ""
    tool_count, last_tool, files, handed_back = 0, "init", [], False
    for record in _json_records(_read_lines(log_path, SUBAGENT_LOG_TAIL_BYTES)):
        if record.get("type") == "user" and not first_prompt_line:
            message = record.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, str):
                first_prompt_line = content.strip().split("\n")[0]
        elif record.get("type") == "assistant":
            for name, tool_input in _tool_uses(record):
                tool_count += 1
                last_tool = name
                file_name = _file_name(tool_input.get("file_path"))
                if file_name and file_name not in files and len(files) < 5:
                    files.append(file_name)
                if name == "SubagentHandback":
                    handed_back = True

    is_working = age_seconds < 300 and not handed_back
    if not is_working and age_seconds >= 1200:
        return None
    about = description or first_prompt_line
    return {
        "id": _opaque_id(Path(log_path).stem.removeprefix("agent-")),
        "name": "",
        "role": clean_role_title(about, free_text=bool(description)),
        "task": description or DEFAULT_TASK,
        "status": "active" if is_working else "completed",
        "is_working": is_working,
        "recently_completed": not is_working and age_seconds < 600,
        "is_part_timer": False,
        "lastTool": _label(last_tool, 40),
        "toolCount": tool_count,
        "files": files,
        "age_seconds": int(age_seconds),
    }, about


def _subagents(subagents_dir: Path) -> list[dict[str, Any]]:
    """The run's recent subagents, working ones first, each with a distinct name."""
    now = time.time()
    found = [s for s in (_subagent(p, now) for p in _newest_first(subagents_dir / "agent-*.jsonl")[:SUBAGENT_LOGS]) if s]
    # Working subagents first, so a working one always claims its persona; then the most recent.
    found.sort(key=lambda pair: (not pair[0]["is_working"], pair[0]["age_seconds"]))
    used_names: set[str] = set()
    for sub, about in found:
        persona = detect_persona_candidate(about)
        if persona and persona not in used_names:
            sub["name"] = persona
            used_names.add(persona)
        else:  # a part-timer contractor
            sub["name"] = generate_friendly_name(sub["id"], about, used_names)
            sub["is_part_timer"] = True
            if "Part-Timer" not in sub["role"] and "Contractor" not in sub["role"]:
                sub["role"] = f"Part-Timer ({sub['role']})"
    return [sub for sub, _about in found]


@router.get("/ui", response_class=HTMLResponse)
@router.get("/visualizer", response_class=HTMLResponse)
def get_visualizer_ui() -> HTMLResponse:
    """Serve the agent office page, exactly as it is on disk.

    Also called by the public /office and /agent-office routes in main.py, so it checks production itself.
    The live state is never baked into the page: it is public, and its data comes only from /live.
    """
    hidden_in_production()
    candidates = [
        REPO_PATH / "agent-office.html",
        REPO_PATH.parent / "vibehq" / "vibehq" / "generator" / "visualizer.html",
        BRAIN_DIR / "agent-office.html",
    ]
    for p in candidates:
        if p.is_file():
            try:
                return HTMLResponse(content=_read_page(p))
            except (OSError, UnicodeDecodeError):  # removed, unreadable or not UTF-8: try the next one
                continue
    return HTMLResponse("<h1>Visualizer interface not found</h1>", status_code=404)


def _read_page(path: Path) -> str:
    """The page's text: read once, then again only when the file's modification time changes."""
    mtime = path.stat().st_mtime_ns
    cached = _page_cache.get(path)
    if cached is None or cached[0] != mtime:
        cached = (mtime, path.read_text(encoding="utf-8"))
        _page_cache[path] = cached
    return cached[1]


@router.get("/assets/{asset_name}")
def get_office_asset(asset_name: str) -> Response:
    """Serve visual style assets for the virtual office visualizer."""
    clean_name = os.path.basename(asset_name)
    for asset_path in (REPO_PATH / "backend" / "static" / "office" / clean_name, BRAIN_DIR / clean_name):
        if asset_path.is_file():
            return FileResponse(asset_path, media_type="image/jpeg")
    return Response(status_code=404)


def build_live_state() -> dict[str, Any]:
    """A summary of the latest Claude Code run of this repo. Every field, exactly:

    - connected: whether a session log was found.
    - session: null, or {is_working (Claude Code's own busy flag), model (fixed: MODEL_NAME)}.
      No session id, no process id.
    - recentEvents: the last RECENT_EVENTS of {source, tool, detail, timestamp}:
      - source: "Claude Orchestrator" or "Subagent Notice";
      - tool: the tool's name, or "TaskComplete";
      - detail: a Bash call's own description, else COMMAND_LABEL; "<Read|Edit|Write> <file name>";
        an Agent call's description, else SUBAGENT_LABEL; the tool's name for any other tool;
        FINISHED_LABEL for a finished background task (never its summary);
      - timestamp: the log's ISO time, or "" if it isn't one.
    - subagents: up to SUBAGENT_LOGS of {id, name, role, task, status, is_working, recently_completed,
      is_part_timer, lastTool, toolCount, files, age_seconds}:
      - id: 12 hex characters derived from the log's id (stable, opaque);
      - name: a core specialist or part-timer name from the fixed lists;
      - role: a fixed role label; or, for a subagent with a description, that description shortened;
        otherwise GENERIC_ROLE. Prefixed "Part-Timer (...)" for part-timers;
      - task: the subagent's own short description (.meta.json), else DEFAULT_TASK. Never its prompt;
      - lastTool: the last tool's name; toolCount and files (up to 5 file names, no folders) cover the
        log's last 256 KB.
    - git: {branch, recentCommits: [] or [{hash, message}]}: the latest commit's short hash and subject.
    - metrics: {totalToolCalls (in the log's last 256 KB), activeSubagents}.
    Every text field is a _label: no control characters or < > " ' ` &, most key-like runs and
    secret-looking name=value pairs hidden (a heuristic: see _label), capped.
    """
    state: dict[str, Any] = {
        "connected": False,
        "session": None,
        "subagents": [],
        "recentEvents": [],
        "git": get_git_info(),
        "metrics": {"totalToolCalls": 0, "activeSubagents": 0},
    }
    project_dir = find_project_dir()
    logs = _newest_first(project_dir / "*.jsonl") if project_dir else []
    if not project_dir or not logs:
        return state

    main_log = logs[0]
    session_id = Path(main_log).stem  # finds the run's files; never sent
    events, tool_count = _main_log_events(main_log)
    subagents = _subagents(project_dir / session_id / "subagents")
    state.update({
        "connected": True,
        "session": {"is_working": _session_is_busy(session_id), "model": MODEL_NAME},
        "subagents": subagents,
        "recentEvents": events[-RECENT_EVENTS:],
        "metrics": {"totalToolCalls": tool_count, "activeSubagents": sum(s["is_working"] for s in subagents)},
    })
    return state


def _cached_live_state() -> dict[str, Any]:
    """build_live_state at most once per LIVE_CACHE_SECONDS, whoever asks: requests in between share it."""
    with _live_lock:
        now = _clock()
        if "state" not in _live_cache or now - _live_cache["at"] >= LIVE_CACHE_SECONDS:
            _live_cache.update(at=now, state=build_live_state())
        return _live_cache["state"]


@router.get("/live")
@limiter.limit(LIVE_LIMIT)
def get_live_state(request: Request) -> dict[str, Any]:  # the rate limiter reads `request`
    """Return real-time Claude Code sessions, active subagents, and recent tool executions.

    Same-origin only: no CORS headers, so no other website can read it from a viewer's browser.
    """
    return _cached_live_state()
