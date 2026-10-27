"""Agent Office live telemetry router: a developer visualiser of local Claude Code runs.

Reads the session logs, subagents and tool calls of local Claude Code runs and gives the virtual office
a summary of them. It is a developer tool:
- every /api/agent-office route is for a signed-in super admin only;
- nothing is readable cross-site (no CORS headers);
- in production every route, the pages included, answers 404 as if it didn't exist.
The /office and /agent-office pages (registered in main.py) stay public: they hold no data, and everything
they show comes from the protected /live feed.
"""
import glob
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse, HTMLResponse

from backend.config import settings
from backend.dependencies import SUPER_ADMIN_ONLY, require_role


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

CLAUDE_HOME = Path.home() / ".claude"
PROJECTS_DIR = CLAUDE_HOME / "projects"
REPO_PATH = Path("/Users/techadmin/Documents/Project/Keevah")
BRAIN_DIR = Path("/Users/techadmin/.gemini/antigravity/brain/9cfaa546-f1eb-4c46-bc19-a7a908fd25ea")

PART_TIMER_NAMES = [
    "Kai", "Finn", "Elena", "Alex", "Maya", "Devon", "Sam", "Zara", "Leo",
    "Nico", "Chloe", "Toby", "Rory", "Iris", "Milo", "Tara",
]


def detect_persona_candidate(task: str) -> str | None:
    """Detect if task belongs to one of the dedicated core specialists."""
    import re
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


def clean_role_title(task: str) -> str:
    """Turn raw prompt instructions into a crisp human role title."""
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

    for prefix in ("You are implementing ", "You are a ", "Build ", "Tidy ", "Review "):
        if t.startswith(prefix):
            t = t[len(prefix):]
    return t[:34].rstrip("., ")


def find_project_dir() -> Path | None:
    """Find the Claude project folder matching this repo."""
    if not PROJECTS_DIR.exists():
        return None
    # Claude formats paths by replacing '/' with '-'
    repo_sanitized = str(REPO_PATH).replace("/", "-")
    target = PROJECTS_DIR / repo_sanitized
    if target.exists():
        return target
    # Fallback to any folder containing Keevah
    matches = list(PROJECTS_DIR.glob("*Keevah*"))
    return matches[0] if matches else None


def get_git_info() -> dict[str, Any]:
    """Fetch recent git status and commits."""
    info = {"branch": "feat/react-dashboard", "recentCommits": [], "uncommittedCount": 0}
    try:
        branch = subprocess.check_output(
            ["git", "-C", str(REPO_PATH), "rev-parse", "--abbrev-ref", "HEAD"],
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        info["branch"] = branch

        status_out = subprocess.check_output(
            ["git", "-C", str(REPO_PATH), "status", "--porcelain"],
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        if status_out:
            info["uncommittedCount"] = len(status_out.splitlines())

        log_out = subprocess.check_output(
            ["git", "-C", str(REPO_PATH), "log", "-n", "3", "--pretty=format:%h|%s|%ar"],
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        if log_out:
            for line in log_out.splitlines():
                parts = line.split("|", 2)
                if len(parts) == 3:
                    info["recentCommits"].append({"hash": parts[0], "message": parts[1], "age": parts[2]})
    except Exception:
        pass
    return info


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
            return HTMLResponse(content=p.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Visualizer interface not found</h1>", status_code=404)


@router.get("/assets/{asset_name}")
def get_office_asset(asset_name: str) -> Response:
    """Serve visual style assets for the virtual office visualizer."""
    clean_name = os.path.basename(asset_name)
    for asset_path in (REPO_PATH / "backend" / "static" / "office" / clean_name, BRAIN_DIR / clean_name):
        if asset_path.is_file():
            return FileResponse(asset_path, media_type="image/jpeg")
    return Response(status_code=404)


@router.get("/live")
def get_live_state() -> dict[str, Any]:
    """Return real-time Claude Code sessions, active subagents, and recent tool executions.

    Same-origin only: no CORS headers, so no other website can read it from a viewer's browser.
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
    if not project_dir:
        return state

    # 1. Latest main session JSONL
    jsonl_files = sorted(glob.glob(str(project_dir / "*.jsonl")), key=os.path.getmtime, reverse=True)
    if not jsonl_files:
        return state

    main_jsonl = jsonl_files[0]
    session_id = Path(main_jsonl).stem

    # 2. Discover matching session info from ~/.claude/sessions/
    session_status = "idle"
    session_pid = None
    session_files = sorted(glob.glob(str(CLAUDE_HOME / "sessions" / "*.json")), key=os.path.getmtime, reverse=True)
    for sf in session_files:
        try:
            with open(sf) as f:
                s_data = json.load(f)
                cwd = s_data.get("cwd", "")
                sid = s_data.get("sessionId", "")
                if str(REPO_PATH) in cwd or sid == session_id:
                    session_status = s_data.get("status", "idle")
                    session_pid = s_data.get("pid")
                    break
        except Exception:
            continue
    state["connected"] = True
    state["session"] = {
        "id": session_id,
        "pid": session_pid,
        "status": session_status,
        "is_working": session_status == "busy",
        "model": "claude-opus-5-5",
    }

    # 3. Read tail of main JSONL for live events
    events = []
    tool_count = 0
    try:
        with open(main_jsonl, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            seek_pos = max(0, size - 262144)  # 256KB tail
            f.seek(seek_pos)
            lines = f.readlines()
            if seek_pos > 0 and lines:
                lines = lines[1:]

            for line in lines:
                try:
                    d = json.loads(line.decode("utf-8", errors="ignore"))
                    tp = d.get("type")
                    ts = d.get("timestamp", "")
                    if tp == "assistant":
                        msg = d.get("message", {})
                        for item in msg.get("content", []):
                            if item.get("type") == "tool_use":
                                tool_count += 1
                                name = item.get("name")
                                inp = item.get("input", {})
                                detail = ""
                                if name == "Bash":
                                    detail = inp.get("description") or inp.get("command", "")[:90]
                                elif name in ("Read", "Edit", "Write"):
                                    p = inp.get("file_path", "")
                                    detail = f"{name} {Path(p).name}" if p else name
                                elif name == "Agent":
                                    detail = inp.get("description") or "Dispatched subagent"
                                else:
                                    detail = name

                                events.append({
                                    "source": "Claude Orchestrator",
                                    "tool": name,
                                    "detail": detail,
                                    "timestamp": ts,
                                })
                    elif tp == "queue-operation" and d.get("operation") == "enqueue":
                        content = str(d.get("content", ""))
                        if "<summary>" in content:
                            import re
                            m = re.search(r"<summary>(.*?)</summary>", content)
                            if m:
                                events.append({
                                    "source": "Subagent Notice",
                                    "tool": "TaskComplete",
                                    "detail": m.group(1),
                                    "timestamp": ts,
                                })
                except Exception:
                    continue
    except Exception:
        pass

    state["recentEvents"] = events[-25:]
    state["metrics"]["totalToolCalls"] = tool_count

    # 4. Read Subagents in subagents/ directory
    subagents_dir = project_dir / session_id / "subagents"
    if subagents_dir.exists():
        sub_files = sorted(glob.glob(str(subagents_dir / "agent-*.jsonl")), key=os.path.getmtime, reverse=True)
        now = time.time()
        raw_subs: list[dict[str, Any]] = []

        for sf in sub_files[:20]:
            mtime = os.path.getmtime(sf)
            age_seconds = now - mtime
            sub_id = Path(sf).stem.replace("agent-", "")
            sub_state: dict[str, Any] = {
                "id": sub_id,
                "name": "",
                "role": "",
                "task": "Working on assigned subtask...",
                "status": "active",
                "lastTool": "init",
                "toolCount": 0,
                "files": [],
                "age_seconds": int(age_seconds),
            }
            # Check if companion .meta.json exists
            meta_path = Path(str(sf).replace(".jsonl", ".meta.json"))
            if meta_path.exists():
                try:
                    with open(meta_path) as mf:
                        m_data = json.load(mf)
                        if m_data.get("description"):
                            sub_state["task"] = m_data["description"]
                except Exception:
                    pass

            try:
                with open(sf, "rb") as f:
                    s_lines = f.readlines()
                    for line in s_lines:
                        try:
                            d = json.loads(line.decode("utf-8", errors="ignore"))
                            if d.get("type") == "user" and sub_state["task"] == "Working on assigned subtask...":
                                content = d.get("message", {}).get("content", "")
                                if isinstance(content, str):
                                    first_line = content.strip().split("\n")[0]
                                    sub_state["task"] = first_line[:70]
                            elif d.get("type") == "assistant":
                                for item in d.get("message", {}).get("content", []):
                                    if item.get("type") == "tool_use":
                                        sub_state["toolCount"] += 1
                                        tool_name = item.get("name")
                                        sub_state["lastTool"] = tool_name
                                        fp = item.get("input", {}).get("file_path")
                                        if fp:
                                            bname = Path(fp).name
                                            if bname not in sub_state["files"] and len(sub_state["files"]) < 5:
                                                sub_state["files"].append(bname)
                                        if tool_name == "SubagentHandback":
                                            sub_state["status"] = "completed"
                        except Exception:
                            continue
            except Exception:
                pass

            is_active = (age_seconds < 300 and sub_state["status"] != "completed")
            sub_state["is_working"] = is_active
            sub_state["status"] = "active" if is_active else "completed"
            sub_state["recently_completed"] = (sub_state["status"] == "completed" and age_seconds < 600)
            sub_state["persona_candidate"] = detect_persona_candidate(sub_state["task"])
            sub_state["role"] = clean_role_title(sub_state["task"])

            # Keep active or reasonably recent (within 20m)
            if is_active or age_seconds < 1200:
                raw_subs.append(sub_state)

        # Sort: Active subagents FIRST (so active always claims its persona), then by lowest age_seconds
        raw_subs.sort(key=lambda s: (not s["is_working"], s["age_seconds"]))

        used_names: set[str] = set()
        final_subs: list[dict[str, Any]] = []
        active_count = 0

        for sub_state in raw_subs:
            cand = sub_state.get("persona_candidate")
            if cand and cand not in used_names:
                sub_state["name"] = cand
                sub_state["is_part_timer"] = False
                used_names.add(cand)
            else:
                # Part-timer contractor agent
                part_name = generate_friendly_name(sub_state["id"], sub_state["task"], used_names)
                sub_state["name"] = part_name
                sub_state["is_part_timer"] = True
                if "Part-Timer" not in sub_state["role"] and "Contractor" not in sub_state["role"]:
                    sub_state["role"] = f"Part-Timer ({sub_state['role']})"

            if sub_state["is_working"]:
                active_count += 1

            final_subs.append(sub_state)

        state["subagents"] = final_subs
        state["metrics"]["activeSubagents"] = active_count

    return state

