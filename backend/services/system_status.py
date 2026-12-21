"""Health checks for the super-admin System page. Every status comes from a real check; nothing is assumed.

Local checks are cheap and run on every page load. Checks that call an outside service (Gemini, the
local Asterisk manager) run on the page only when a super-admin asks, because they take seconds and use quota;
the outage alerts also run them on a timer (backend/services/alerts/monitors.py).
"""
import asyncio
import os
import shutil
import time
import tomllib
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import AuditEvent, CallLog, Tenant
from backend.services import asterisk_config, gemini_key
from backend.services.ai_models import AiModels
from backend.services.ami_service import AmiAuthError, AmiClient, AmiError, AmiProtocolError, check_ami
from backend.services.live_calls import registry

PROJECT_DIR = Path(__file__).resolve().parents[2]
# Written by the telephony service when the backend can't take a call record (telephony/server.py).
FAILED_INGEST_DIR = Path(settings.log_dir) / "failed_ingest"
LOW_DISK_BYTES = 1024**3
PROBE_TIMEOUT = 2.0

Status = Literal["ok", "warning", "error", "not_configured"]


@dataclass
class Check:
    name: str
    label: str
    status: Status
    detail: str

    def as_dict(self) -> dict:
        return asdict(self)


def app_version() -> str:
    try:
        return tomllib.loads((PROJECT_DIR / "pyproject.toml").read_text())["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "unknown"


def _database_file() -> Path | None:
    url = settings.database_url
    if not url.startswith("sqlite:///") or url.endswith(":memory:"):
        return None
    return Path(url.removeprefix("sqlite:///"))


def _size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def check_database(db: Session) -> Check:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - any failure here means the database is unusable
        return Check("database", "Database", "error", f"Query failed: {type(exc).__name__}")
    path = _database_file()
    if path is None:
        return Check("database", "Database", "ok", "Responding (not a local SQLite file)")
    files = [p for p in (path, Path(f"{path}-wal")) if p.exists()]
    return Check("database", "Database", "ok", f"Responding; {_size(sum(p.stat().st_size for p in files))} on disk")


def check_disk() -> Check:
    path = _database_file()
    folder = path.parent if path is not None else PROJECT_DIR
    usage = shutil.disk_usage(folder if folder.exists() else PROJECT_DIR)
    detail = f"{_size(usage.free)} free of {_size(usage.total)}"
    return Check("disk", "Disk space", "warning" if usage.free < LOW_DISK_BYTES else "ok", detail)


async def check_telephony() -> Check:
    """Ask the telephony service's FastAGI listener for its health answer (a real exchange, not a port scan)."""
    if not settings.telephony_enabled:  # off on purpose: a known state, not a fault
        return Check("telephony", "Telephony service", "not_configured",
                     "Not started on this computer. Answering live calls needs Linux with Asterisk.")
    host, port = settings.fastagi_host, settings.fastagi_port
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), PROBE_TIMEOUT)
    except (OSError, TimeoutError):
        return Check("telephony", "Telephony service", "error", f"Not reachable on {host}:{port}; calls go to the fallback")
    try:
        writer.write(f"agi_network: yes\nagi_request: agi://{host}:{port}/health\n\n".encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), PROBE_TIMEOUT)
        writer.write(b"200 result=1\n")
        await writer.drain()
    except (OSError, TimeoutError):
        line = b""
    finally:
        writer.close()
    if line.startswith(b'SET VARIABLE KEEVAH_HEALTH "ok"'):
        return Check("telephony", "Telephony service", "ok", f"Answering on {host}:{port}")
    return Check("telephony", "Telephony service", "error", f"Something on {host}:{port} did not answer the health check")


def check_failed_ingest() -> Check:
    files = list(FAILED_INGEST_DIR.glob("*.json.enc")) if FAILED_INGEST_DIR.is_dir() else []
    if not files:
        return Check("failed_ingest", "Unsaved call records", "ok", "None waiting")
    hours = (time.time() - min(f.stat().st_mtime for f in files)) / 3600
    count = f"{len(files)} call record{'s' if len(files) != 1 else ''}"
    return Check("failed_ingest", "Unsaved call records", "warning",
                 f"{count} waiting, oldest {hours:.0f} h; run python -m scripts.replay_failed_ingest")


# The end reason the telephony service records when it couldn't connect to Gemini at all.
GEMINI_UNREACHABLE_END_REASON = "connect_failed"
# Call endings that mean the AI itself let the caller down (Gemini unreachable, or the session died mid-call).
AI_PROBLEM_END_REASONS = (GEMINI_UNREACHABLE_END_REASON, "bridge_closed")


def check_ai_problems(db: Session, tenant_id: int | None = None) -> Check:
    """Every organisation's calls, or one organisation's (shown to its own staff, so no server paths)."""
    since = utcnow() - timedelta(hours=24)
    query = select(func.count(CallLog.id)).where(
        CallLog.started_at >= since, CallLog.end_reason.in_(AI_PROBLEM_END_REASONS), CallLog.is_test.is_(False))
    if tenant_id is not None:
        query = query.where(CallLog.tenant_id == tenant_id)
    count = db.scalar(query)
    if not count:
        return Check("ai_problems", "AI problems (24 h)", "ok", "No calls lost the AI in the last 24 hours")
    calls = f"{count} call{'s' if count != 1 else ''}"
    detail = f"{calls} in the last 24 hours couldn't reach the AI or lost it mid-call"
    return Check("ai_problems", "AI problems (24 h)", "warning",
                 detail if tenant_id is not None else f"{detail}; see logs/telephony.log")


def check_email(db: Session, tenant: Tenant | None = None) -> Check:
    """Call-summary emails nobody received in the last 24 hours, or recipients waiting on a server that isn't set up.
    With an organisation: only its own sends, and "not in use" means it has no recipient."""
    from backend.services.email_service import resolve_smtp_config

    name, label = "email", "Call summary emails (24 h)"
    query = select(func.count(AuditEvent.id)).where(
        AuditEvent.action.in_(("call_logs.email_failed", "call_logs.email_not_sent")),
        AuditEvent.created_at >= utcnow() - timedelta(hours=24))
    if tenant is not None:
        query = query.where(AuditEvent.tenant_id == tenant.id)
    failed = db.scalar(query)
    if failed:
        emails = f"{failed} email{'s' if failed != 1 else ''}"
        return Check(name, label, "warning", f"{emails} couldn't be sent in the last 24 hours; see the audit log")
    if tenant is not None:
        if not tenant.notification_email:
            return Check(name, label, "not_configured", "Not in use: no summary recipient is set")
        if resolve_smtp_config(db) is None:
            return Check(name, label, "warning", "A recipient is set, but no email server is set up yet")
        return Check(name, label, "ok", "None failed in the last 24 hours")
    waiting = db.scalar(select(func.count(Tenant.id)).where(Tenant.notification_email.is_not(None)))
    if not waiting:
        return Check(name, label, "not_configured", "Not in use: no organisation has a summary recipient")
    if resolve_smtp_config(db) is None:
        orgs = f"{waiting} organisation{'s' if waiting != 1 else ''}"
        return Check(name, label, "warning", f"{orgs} want call summaries, but no email server is set up")
    return Check(name, label, "ok", "None failed in the last 24 hours")


def check_alerts(db: Session) -> Check:
    """Whether outage alerts can reach the super admins at all (they go by email)."""
    from backend.models import Incident, User, UserRole
    from backend.services.email_service import resolve_smtp_config

    name, label = "alerts", "Outage alerts"
    if resolve_smtp_config(db) is None:
        return Check(name, label, "warning", "Alerts can't be delivered: no email server")
    email_down = db.scalar(select(Incident.id).where(
        Incident.key == "email", Incident.tenant_id.is_(None), Incident.closed_at.is_(None)))
    if email_down is not None:
        return Check(name, label, "warning", "Alerts can't be delivered: the email server isn't working")
    count = db.scalar(select(func.count(User.id)).where(User.role == UserRole.super_admin, User.is_active.is_(True)))
    if not count:
        return Check(name, label, "warning", "Alerts can't be delivered: no active super admin")
    return Check(name, label, "ok", f"Emailed to {count} super admin{'s' if count != 1 else ''}")


AI_NOTICE_NAMED = 5  # organisations named in the AI notice check; the rest are counted


def check_ai_notice(db: Session) -> Check:
    """Each active organisation's AI notice recording, for its current wording, voice and live model. Without one,
    its calls still open with the notice: the AI says it (telephony/server.py)."""
    from backend.services import ai_notice

    name, label = "ai_notice", "AI notice audio"
    notices = ai_notice.active_notices(db)
    if not notices:
        return Check(name, label, "not_configured", "Not in use: no active organisation")
    missing = [tenant.name for tenant, notice in notices if not ai_notice.audio_ready(notice.key)]
    if not missing:
        return Check(name, label, "ok", "Recorded for every organisation")
    detail = "; ".join(f"AI notice audio missing for {org}" for org in missing[:AI_NOTICE_NAMED])
    if len(missing) > AI_NOTICE_NAMED:
        detail += f"; and {len(missing) - AI_NOTICE_NAMED} more"
    return Check(name, label, "warning", f"{detail}. Until it's recorded the AI says it on each call; it's tried "
                                         "again every hour.")


def check_waiting_audio(db: Session) -> Check:
    """Each organisation's waiting audio can play (backend/services/waiting_audio.py); calls fall back to the hold
    tone when it can't."""
    from backend.services import waiting_audio

    return waiting_audio.check(db)


def check_asterisk_config(db: Session) -> Check:
    """The folder Keevah writes each organisation's Asterisk trunk and route into (services/asterisk_config.py)."""
    name, label = "asterisk_config", "Asterisk wiring"
    if not asterisk_config.enabled():
        return Check(name, label, "not_configured", "ASTERISK_CONFIG_DIR isn't set: trunks are set up by hand")
    folder = Path(settings.asterisk_config_dir)
    if not (folder.is_dir() and os.access(folder, os.W_OK)):
        return Check(name, label, "error", f"Keevah can't write {folder}; run the installer again to fix it")
    wired = sum(asterisk_config.is_wired(t) for t in db.scalars(select(Tenant)))
    return Check(name, label, "ok", f"{wired} organisation{'s' if wired != 1 else ''} wired to Asterisk")


MEETING_CONTEXT = "keevah-meeting"
MEETING_FIX = "run: sudo bash scripts/fix-asterisk.sh (or update Keevah, which runs it)"
_MEETING_CHECK_SECONDS = 60.0
_meeting_checked: tuple[float, Check | None] = (0.0, None)


async def check_meeting_dialplan() -> Check | None:
    """Asterisk has the [keevah-meeting] context a conference call is rung into (asterisk/extensions.conf.example).
    Updates never edit a hand-made extensions.conf, so an install from before meetings can lack it, and then nobody
    rings. Asked of Asterisk's manager (ShowDialPlan, which the manager user's "reporting" permission allows) and
    remembered for a minute. None, so no row, when it can't be asked: no manager set up, not reachable, refused."""
    global _meeting_checked
    if not settings.asterisk_ami_username:
        return None
    asked, last = _meeting_checked
    if time.monotonic() - asked < _MEETING_CHECK_SECONDS:
        return last
    name, label = "meeting_dialplan", "Meeting dialplan"
    result: Check | None
    try:
        async with AmiClient(settings.asterisk_ami_host, settings.asterisk_ami_port, settings.asterisk_ami_username,
                             settings.asterisk_ami_secret, timeout=PROBE_TIMEOUT) as ami:
            events = await ami.action_list("ShowDialPlan", Context=MEETING_CONTEXT)
    except (AmiAuthError, AmiProtocolError, OSError, TimeoutError):
        result = None
    except AmiError as exc:
        said = str(exc).lower()
        result = (Check(name, label, "warning", f"Asterisk has no [{MEETING_CONTEXT}] context, so a conference call "
                                                f"rings nobody; {MEETING_FIX}")
                  if "context" in said and "permission" not in said else None)
    else:
        if not events:
            result = Check(name, label, "warning", f"Asterisk has no [{MEETING_CONTEXT}] context, so a conference "
                                                   f"call rings nobody; {MEETING_FIX}")
        elif not any(e.get("Extension") == "keeva" for e in events):
            result = Check(name, label, "warning", f"[{MEETING_CONTEXT}] is an older copy without Keeva's note-taking "
                                                   f"line; copy it again from asterisk/extensions.conf.example")
        else:
            result = Check(name, label, "ok", f"[{MEETING_CONTEXT}] is in Asterisk's dialplan")
    _meeting_checked = (time.monotonic(), result)
    return result


CONSULT_CONTEXT = "keevah-consult"
_consult_checked: tuple[float, Check | None] = (0.0, None)


async def check_consult_dialplan() -> Check | None:
    """Asterisk has the [keevah-consult] context a warm transfer rings the colleague into (asterisk/extensions.conf.example).
    Without it a colleague's phone rings and goes silent when answered, and the caller is told the transfer can't be
    done. Asked, remembered and silent the same way as check_meeting_dialplan."""
    global _consult_checked
    if not settings.asterisk_ami_username:
        return None
    asked, last = _consult_checked
    if time.monotonic() - asked < _MEETING_CHECK_SECONDS:
        return last
    name, label = "consult_dialplan", "Warm transfer dialplan"
    missing = Check(name, label, "warning", f"Asterisk has no [{CONSULT_CONTEXT}] context, so a warm transfer rings the "
                                            f"colleague but never asks them, and the caller is offered a message; {MEETING_FIX}")
    result: Check | None
    try:
        async with AmiClient(settings.asterisk_ami_host, settings.asterisk_ami_port, settings.asterisk_ami_username,
                             settings.asterisk_ami_secret, timeout=PROBE_TIMEOUT) as ami:
            events = await ami.action_list("ShowDialPlan", Context=CONSULT_CONTEXT)
    except (AmiAuthError, AmiProtocolError, OSError, TimeoutError):
        result = None
    except AmiError as exc:
        said = str(exc).lower()
        result = missing if "context" in said and "permission" not in said else None
    else:
        result = (missing if not events
                  else Check(name, label, "ok", f"[{CONSULT_CONTEXT}] is in Asterisk's dialplan"))
    _consult_checked = (time.monotonic(), result)
    return result


def check_live_calls() -> Check:
    count = len(registry.active(None))
    return Check("live_calls", "Calls in progress", "ok", f"{count} right now")


def check_recordings_storage(db: Session) -> Check | None:
    """The call recordings' size and their disk's free space (#32); None (no line) while no organisation records."""
    from backend.services import call_recording

    if db.scalar(select(Tenant.id).where(Tenant.call_recording_enabled.is_(True)).limit(1)) is None:
        return None
    name, label = "recordings_storage", "Call recordings storage"
    try:
        status = call_recording.storage_status()
    except OSError as exc:
        return Check(name, label, "error", f"Can't read the recordings folder's disk ({exc.strerror or exc})")
    detail = f"{_size(status['used_bytes'])} used; {_size(status['free_bytes'])} free"
    if status["low"]:
        return Check(name, label, "warning", f"{detail}. Space is low: free some, or keep recordings for less time")
    return Check(name, label, "ok", detail)


async def local_checks(db: Session) -> list[Check]:
    checks = [check_database(db), check_disk(), await check_telephony(), check_failed_ingest(),
              check_live_calls(), check_ai_problems(db), check_email(db), check_alerts(db), check_ai_notice(db),
              check_waiting_audio(db), check_asterisk_config(db), check_recordings_storage(db)]
    checks = [check for check in checks if check is not None]
    return checks + [c for c in (await check_consult_dialplan(), await check_meeting_dialplan()) if c]


async def check_gemini(chosen: "AiModels", api_key: str | None = None) -> list[Check]:
    """Confirm the API key works and the chosen models exist (models.get; no audio session is opened). api_key:
    the key to check; None reads the one in use."""
    from google import genai

    key = gemini_key.current() if api_key is None else api_key
    if not key.strip():
        return [Check("gemini_api_key", "Gemini API key", "not_configured",
                      "No Gemini API key yet (Settings > AI models); the dashboard works, but calls can't be answered")]
    client = genai.Client(api_key=key)
    results = []
    models = [("gemini_live_model", "Live voice model", chosen.live_model),
              ("gemini_summary_model", "Summary model", chosen.summary_model)]
    if chosen.summary_fallback_model:
        models.append(("gemini_summary_fallback_model", "Backup summary model", chosen.summary_fallback_model))
    for name, label, model in models:
        try:
            await asyncio.wait_for(client.aio.models.get(model=model), 15)
            results.append(Check(name, label, "ok", f"{model} is available"))
        except TimeoutError:
            results.append(Check(name, label, "error", f"Gemini didn't answer within 15 s for {model}"))
        except Exception as exc:  # noqa: BLE001 - report the provider's status code, never its message body
            code = getattr(exc, "code", None) or type(exc).__name__
            hint = " (retired or not available to this key)" if code == 404 else ""
            results.append(Check(name, label, "error", f"{model}: {code}{hint}"))
    return results


async def check_asterisk() -> list[Check]:
    if not settings.asterisk_ami_username:
        return [Check("asterisk_ami", "Local Asterisk manager", "not_configured",
                      "ASTERISK_AMI_USERNAME isn't set; warm transfers can't ring agents")]
    ok, detail = await check_ami(settings.asterisk_ami_host, settings.asterisk_ami_port,
                                 settings.asterisk_ami_username, settings.asterisk_ami_secret, allow_loopback=True)
    return [Check("asterisk_ami", "Local Asterisk manager", "ok" if ok else "error", detail)]
