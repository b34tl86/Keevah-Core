"""The checks behind the outage alerts, each a scheduler job that hands its results to the alert engine.

They watch what calls depend on: the telephony service, Keevah's own Asterisk, Gemini, the email server, and each
organisation's trunk *as Keevah's Asterisk sees it*, read through the local manager connection. They never log in to
a customer's PBX on a timer: that login doesn't carry calls, a firewalled or changed password would raise false
alarms, and repeated failed logins can make a PBX block the AI server's address. That login stays on the
"Test connection" button only.
"""
import asyncio
import logging
import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import CallLog, Tenant
from backend.services import ai_models, gemini_key, system_status, test_calls
from backend.services.alerts.engine import REMIND_AT, AlertEngine, Observation
from backend.services.ami_service import AmiClient, AmiError
from backend.services.scheduler import Job
from backend.services.wording import possessive

log = logging.getLogger(__name__)

GEMINI_FAILED_CALLS = 3  # this many calls that couldn't reach Gemini ...
GEMINI_WINDOW = timedelta(minutes=10)  # ... within this long means Gemini is down, whatever models.get says
LINE_WORKERS = 5  # local manager connections at a time for the trunk checks
REGISTRATION_OK = {"registered", "unknown"}
# Asterisk's AMI says Reachable / Unreachable, its CLI Avail / Unavail. Unknown and NonQualified mean qualify can't
# tell (or is off): not a reason to alarm anyone.
CONTACT_OK = {"reachable", "avail", "unknown", "nonqualified", "nonqual"}


# ------------------------------------------------------------------ one check each


async def telephony_observation() -> Observation | None:
    """None when telephony is off on purpose (nothing to watch)."""
    if not settings.telephony_enabled:
        return None
    check = await system_status.check_telephony()
    return Observation("telephony", None, check.status == "ok", "Telephony service isn't answering", check.detail)


async def asterisk_observation() -> Observation | None:
    """Keevah's own Asterisk, through its local manager; None when the manager isn't set up (nothing to watch)."""
    [check] = await system_status.check_asterisk()
    if check.status == "not_configured":
        return None
    return Observation("asterisk", None, check.status == "ok", "Keevah's Asterisk isn't answering", check.detail)


async def gemini_observation(session_factory: Callable[[], Session], check=system_status.check_gemini,
                             now: Callable[[], datetime] = utcnow) -> Observation | None:
    """The models check, or calls that couldn't connect to Gemini: either one failing means Gemini is down. Test
    calls aren't counted, as on the System page. None without an API key (nothing to watch)."""
    def has_key() -> bool:
        with session_factory() as db:
            return bool(gemini_key.current(db))

    if not await asyncio.to_thread(has_key):
        return None

    def read() -> tuple[ai_models.AiModels, int]:
        with session_factory() as db:
            failed = db.scalar(select(func.count(CallLog.id)).where(
                CallLog.end_reason == system_status.GEMINI_UNREACHABLE_END_REASON,
                CallLog.started_at >= now() - GEMINI_WINDOW, CallLog.is_test.is_(False)))
            return ai_models.get_models(db), failed or 0

    chosen, failed_calls = await asyncio.to_thread(read)
    problems = [f"{c.label}: {c.detail}" for c in await check(chosen) if c.status != "ok"]
    if failed_calls >= GEMINI_FAILED_CALLS:
        problems.insert(0, f"{failed_calls} calls in the last 10 minutes couldn't connect to Gemini")
    detail = "; ".join(problems) if problems else "Models available; calls connecting"
    return Observation("gemini", None, not problems, "Gemini can't be reached", detail)


def smtp_login(config, timeout: float = 12) -> tuple[bool, str]:
    """Connect to the email server and log in, as sending would, then leave. Nothing is sent."""
    where = f"{config.host}:{config.port}"
    context = ssl.create_default_context()
    try:
        if config.port == 465:
            server = smtplib.SMTP_SSL(config.host, config.port, context=context, timeout=timeout)
        else:
            server = smtplib.SMTP(config.host, config.port, timeout=timeout)
        with server:
            if config.port != 465 and config.use_tls:
                server.starttls(context=context)
            if config.username and config.password:
                server.login(config.username, config.password)
    except smtplib.SMTPAuthenticationError:
        return False, f"{where} refused the user name or password"
    except (smtplib.SMTPException, OSError) as exc:  # includes timeouts and refused connections
        return False, f"Couldn't connect to {where} ({type(exc).__name__})"
    return True, f"Signed in to {where}"


def email_observation(session_factory: Callable[[], Session], probe=smtp_login) -> Observation | None:
    """None when no email server is set up: there's nothing to watch (the System page says alerts can't go out)."""
    from backend.services.email_service import resolve_smtp_config

    with session_factory() as db:
        config = resolve_smtp_config(db)
    if config is None:
        return None
    ok, detail = probe(config)
    return Observation("email", None, ok, "Email server isn't working", detail)


# ------------------------------------------------------------------ organisations' lines


@dataclass(frozen=True)
class Line:
    tenant_id: int
    name: str
    trunk: str


def line_key(tenant_id: int) -> str:
    return f"line:{tenant_id}"


def watched_lines(db: Session) -> list[Line]:
    """Active organisations whose phone wiring is complete: both the trunk and its route are entered, as a test call
    needs. A trunk alone may be a guess still being typed in; watching it could raise a false "Phone line down"."""
    tenants = db.scalars(select(Tenant).where(Tenant.is_active.is_(True)).order_by(Tenant.id))
    return [Line(t.id, t.name, wired[0]) for t in tenants if (wired := test_calls.wiring(t))]


def local_manager() -> AmiClient | None:
    """Keevah's own Asterisk manager (ASTERISK_AMI_*), never an organisation's PBX."""
    if not settings.asterisk_ami_username:
        return None
    return AmiClient(settings.asterisk_ami_host, settings.asterisk_ami_port,
                     settings.asterisk_ami_username, settings.asterisk_ami_secret)


def _line(line: Line, ok: bool, detail: str) -> Observation:
    return Observation(line_key(line.tenant_id), line.tenant_id, ok, f"Phone line down for {line.name}", detail)


async def _contact_observation(ami: AmiClient, line: Line) -> Observation | None:
    """A trunk without a registration: its AOR contacts, as Asterisk's qualify sees them."""
    try:
        events = await ami.action_list("PJSIPShowEndpoint", Endpoint=line.trunk)
    except AmiError as exc:
        if "unable to retrieve endpoint" in str(exc).lower():
            return _line(line, False, f"Asterisk has no trunk called {line.trunk}.")
        log.warning("Line check for %s: the manager refused PJSIPShowEndpoint: %s", line.trunk, exc)
        return None  # can't tell (e.g. the manager user may not read endpoints)
    statuses = [e.get("Status", "") for e in events if e.get("Event") == "ContactStatusDetail"]
    if not statuses:
        return _line(line, False, f"Trunk {line.trunk} has no contact in Asterisk")
    good = [s for s in statuses if s.lower() in CONTACT_OK]
    if good:
        return _line(line, True, f"Trunk {line.trunk} is {good[0]}")
    return _line(line, False, f"Trunk {line.trunk} is {statuses[0]}")


async def line_observations(lines: list[Line], ami_factory: Callable[[], AmiClient | None] = local_manager,
                            ) -> list[Observation]:
    """Each trunk's state through the local manager: its outbound registration is Registered or, with no
    registration, a contact is reachable. When the manager itself can't be reached nothing is reported: the
    Asterisk check reports that, and every line going "down" with it would only be noise."""
    if not lines or (first := ami_factory()) is None:
        return []
    try:
        async with first as ami:
            try:
                events = await ami.action_list("PJSIPShowRegistrationsOutbound")
            except AmiError:
                events = []  # none set up (some versions answer with an error); the contacts still tell
    except (OSError, TimeoutError, AmiError) as exc:
        log.warning("Line checks skipped: the local Asterisk manager can't be reached (%s)", type(exc).__name__)
        return []

    # The list also carries an AuthDetail for each registration's outbound auth (often named like the trunk, and
    # with no Status): only the registrations themselves say anything. One whose state Asterisk can't find (no
    # Status, e.g. during a reload) can't tell either, so the trunk's contact decides instead.
    registrations = [e for e in events if e.get("Event") == "OutboundRegistrationDetail" and e.get("Status")]
    results: list[Observation] = []
    by_contact: asyncio.Queue[Line] = asyncio.Queue()
    for line in lines:
        mine = [r["Status"] for r in registrations if line.trunk in (r.get("ObjectName"), r.get("Endpoint"))]
        if not mine:
            by_contact.put_nowait(line)
        elif good := [s for s in mine if s.lower() in REGISTRATION_OK]:
            results.append(_line(line, True, f"Trunk {line.trunk} is {good[0]}"))
        else:
            results.append(_line(line, False, f"Trunk {possessive(line.trunk)} registration is {mine[0]}"))

    async def worker() -> None:
        client = ami_factory()
        if client is None:
            return
        line = None
        try:
            async with client as ami:
                while not by_contact.empty():
                    line = by_contact.get_nowait()
                    if (observation := await _contact_observation(ami, line)) is not None:
                        results.append(observation)
                    line = None
        except (OSError, TimeoutError, AmiError) as exc:
            # This round says nothing about the line being read when the connection broke.
            log.warning("Line check for %s didn't finish (%s)", line.trunk if line else "-", type(exc).__name__)

    await asyncio.gather(*(worker() for _ in range(min(LINE_WORKERS, by_contact.qsize()))))
    return sorted(results, key=lambda o: o.tenant_id)


async def lines_round(engine: AlertEngine, session_factory: Callable[[], Session],
                      ami_factory: Callable[[], AmiClient | None] = local_manager,
                      find_lines: Callable[[Session], list[Line]] = watched_lines) -> None:
    def read() -> list[Line]:
        with session_factory() as db:
            return find_lines(db)

    lines = await asyncio.to_thread(read)
    why = "the organisation was deactivated or its phone wiring removed"
    if ami_factory() is None:  # without the local manager nothing can read a trunk
        lines, why = [], "Keevah's Asterisk manager isn't set up"
    watched = {(line_key(line.tenant_id), line.tenant_id) for line in lines}
    for key, tenant_id in await asyncio.to_thread(engine.open_keys, "line:") - watched:
        await asyncio.to_thread(engine.forget, key, tenant_id, why)
    observations = await line_observations(lines, ami_factory)
    await asyncio.to_thread(engine.observe, observations)


# ------------------------------------------------------------------ the jobs


def jobs(engine: AlertEngine, session_factory: Callable[[], Session]) -> list[Job]:
    """The monitors and the daily reminder (REMIND_AT, server time), for the scheduler."""

    async def report(observation: Observation | None, key: str) -> None:
        if observation is None:
            await asyncio.to_thread(engine.forget, key, None, "not set up any more")
        else:
            await asyncio.to_thread(engine.observe, [observation])

    async def telephony() -> None:
        await report(await telephony_observation(), "telephony")

    async def asterisk() -> None:
        await report(await asterisk_observation(), "asterisk")

    async def gemini() -> None:
        await report(await gemini_observation(session_factory), "gemini")

    async def lines() -> None:
        await lines_round(engine, session_factory)

    def email() -> None:  # smtplib blocks: the scheduler runs this in a thread
        observation = email_observation(session_factory)
        if observation is None:
            engine.forget("email", None, "no email server is set up")
        else:
            engine.observe([observation])

    return [
        Job("monitor_telephony", telephony, every=timedelta(seconds=60)),
        Job("monitor_asterisk", asterisk, every=timedelta(seconds=60)),
        Job("monitor_gemini", gemini, every=timedelta(minutes=5)),
        Job("monitor_lines", lines, every=timedelta(minutes=5)),
        Job("monitor_email", email, every=timedelta(minutes=15)),
        Job("alert_reminder", engine.remind, daily_at=REMIND_AT),
    ]
