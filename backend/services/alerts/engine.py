"""Turns check results into incidents and alert emails to the super admins, without storms.

- A problem opens after two failed checks in a row and closes after two good ones. Nothing repeats while it stays
  down, so a check that wobbles (down, up once, down) stays one incident.
- Every change from one call to `observe` goes into one notice.
- At most 12 notices go out in any rolling hour, and none in the first two minutes after start.
- While the email server itself is down nothing is tried; its "resolved" line says when it was down.
- One reminder a day while anything is open (`remind`, run by the scheduler).

What hasn't gone out yet is kept on the incident rows (down_sent / recovered_sent), not in memory, so it goes out
with the next notice that can be sent, after a restart too. Counts of results in a row live in memory: after a
restart a check needs two results in a row again before anything changes, and an incident that was open stays open
without a second "down".

Every method blocks (database, SMTP): call them from a thread in async code.
"""
import logging
import threading
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import Incident
from backend.services.notifications import Notice, notify_operators
from backend.services.public_links import public_url

log = logging.getLogger(__name__)

FAILS_TO_OPEN = 2
OKS_TO_CLOSE = 2
MAX_PER_HOUR = 12
QUIET = timedelta(seconds=120)  # after start: the first checks of a restart decide nothing on their own
RETRY_AFTER = timedelta(minutes=5)  # after a notice that reached nobody
MAX_LINES = 20
EMAIL_KEY = "email"  # the email server's own check: while it's down, nothing can be emailed
TITLE_MAX, DETAIL_MAX = 300, 2000


@dataclass(frozen=True)
class Observation:
    key: str  # "telephony", "asterisk", "gemini", "email", "backup", "line:<tenant_id>"
    tenant_id: int | None
    ok: bool
    title: str  # the problem, as an incident's title: "Telephony service isn't answering"
    detail: str


@dataclass
class _Run:
    """The latest results in a row for one check: all good or all failed, how many, and since when."""
    ok: bool
    count: int
    since: datetime


def _when(at: datetime) -> str:
    return f"{at.day} {at:%b %H:%M}"


def _duration(start: datetime, end: datetime) -> str:
    minutes = round((end - start).total_seconds() / 60)
    if minutes < 1:
        return "under a minute"
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h" if hours else f"{days} d"
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{minutes} min"


def _down_line(i: Incident) -> str:
    return f"Down · {i.title}, since {_when(i.opened_at)} UTC." + (f" {i.detail}" if i.detail else "")


def _still_line(i: Incident, now: datetime) -> str:
    return (f"Still down · {i.title}, since {_when(i.opened_at)} UTC ({_duration(i.opened_at, now)})."
            + (f" {i.detail}" if i.detail else ""))


def _resolved_line(i: Incident) -> str:
    unsent = ", so alerts couldn't be emailed" if i.key == EMAIL_KEY else ""
    return (f"Resolved · {i.title}. It was down from {_when(i.opened_at)} to {_when(i.closed_at)} UTC "
            f"({_duration(i.opened_at, i.closed_at)}){unsent}.")


def _notice(new: list[Incident], still: list[Incident], ended: list[Incident], now: datetime) -> Notice:
    critical = bool(new or still)
    items = [("Down", i) for i in new] + [("Still down", i) for i in still] + [("Resolved", i) for i in ended]
    if len(items) == 1:
        word, only = items[0]
        text = only.title if word == "Down" else f"{word} · {only.title}"
    else:
        counts = [(len(new), "down"), (len(still), "still down"), (len(ended), "resolved")]
        text = ", ".join(f"{n} {word}" for n, word in counts if n)
    lines = [*map(_down_line, new), *(_still_line(i, now) for i in still), *map(_resolved_line, ended)]
    if len(lines) > MAX_LINES:
        lines = [*lines[:MAX_LINES], f"And {len(lines) - MAX_LINES} more: see the System page."]
    return Notice(subject=("Keevah: Critical · " if critical else "Keevah: ") + text, lines=lines,
                  severity="critical" if critical else "info", link=public_url("/system"))


def _same_tenant(tenant_id: int | None):
    return Incident.tenant_id.is_(None) if tenant_id is None else Incident.tenant_id == tenant_id


class AlertEngine:
    def __init__(self, session_factory: Callable[[], Session], notify=notify_operators,
                 now: Callable[[], datetime] = utcnow):
        self._session_factory, self._notify, self._now = session_factory, notify, now
        self._started = now()
        self._lock = threading.Lock()  # monitors report from several threads at once
        self._runs: dict[tuple[str, int | None], _Run] = {}
        self._sent: deque[datetime] = deque()  # when each notice of the last hour went out
        self._retry_at: datetime | None = None
        self._reminder_due = False

    def observe(self, observations: Iterable[Observation]) -> None:
        """Record one round of results, then send what has changed (when sending is allowed)."""
        observations = list(observations)
        with self._lock, self._session_factory() as db:
            now = self._now()
            try:
                self._record(db, observations, now)
                db.commit()
            except SQLAlchemyError:  # e.g. an organisation deleted mid-round; the next round tries again
                db.rollback()
                log.exception("Alerts: couldn't record this round's results")
            self._flush(db, now)

    def remind(self) -> None:
        """The daily reminder: one notice listing what is still open, if anything is."""
        with self._lock, self._session_factory() as db:
            if db.scalar(select(Incident.id).where(Incident.closed_at.is_(None)).limit(1)) is None:
                self._reminder_due = False
                return
            self._reminder_due = True  # held, like any notice, until it can go out
            self._flush(db, self._now())

    def forget(self, key: str, tenant_id: int | None = None, reason: str = "No longer watched") -> None:
        """Stop watching a check (not set up any more, organisation deactivated): its open incident closes quietly."""
        with self._lock, self._session_factory() as db:
            self._runs.pop((key, tenant_id), None)
            incident = db.scalar(select(Incident).where(
                Incident.key == key, _same_tenant(tenant_id), Incident.closed_at.is_(None)))
            if incident is None:
                return
            incident.closed_at = self._now()
            incident.detail = f"{reason}. {incident.detail}".strip()[:DETAIL_MAX]
            incident.down_sent = incident.recovered_sent = True  # nothing to tell anyone
            db.commit()

    def open_keys(self, prefix: str = "") -> set[tuple[str, int | None]]:
        with self._session_factory() as db:
            rows = db.execute(select(Incident.key, Incident.tenant_id).where(
                Incident.closed_at.is_(None), Incident.key.startswith(prefix, autoescape=True)))
            return {(key, tenant_id) for key, tenant_id in rows}

    def _record(self, db: Session, observations: list[Observation], now: datetime) -> None:
        open_ = {(i.key, i.tenant_id): i for i in db.scalars(select(Incident).where(Incident.closed_at.is_(None)))}
        for obs in observations:
            ident = (obs.key, obs.tenant_id)
            run = self._runs.get(ident)
            if run is None or run.ok != obs.ok:
                run = self._runs[ident] = _Run(obs.ok, 0, now)
            run.count += 1
            incident = open_.get(ident)
            if not obs.ok:
                if incident is not None:  # still down: keep the latest words, say nothing
                    incident.title, incident.detail = obs.title[:TITLE_MAX], obs.detail[:DETAIL_MAX]
                elif run.count >= FAILS_TO_OPEN:
                    incident = Incident(key=obs.key, tenant_id=obs.tenant_id, title=obs.title[:TITLE_MAX],
                                        detail=obs.detail[:DETAIL_MAX], opened_at=run.since)
                    db.add(incident)
                    open_[ident] = incident
            elif incident is not None and run.count >= OKS_TO_CLOSE:
                incident.closed_at = run.since
                del open_[ident]

    def _email_down(self, db: Session) -> bool:
        return db.scalar(select(Incident.id).where(
            Incident.key == EMAIL_KEY, Incident.tenant_id.is_(None), Incident.closed_at.is_(None))) is not None

    def _flush(self, db: Session, now: datetime) -> None:
        """Send everything not yet sent as one notice, unless now is too early, too busy, or email is down."""
        if now - self._started < QUIET or (self._retry_at is not None and now < self._retry_at):
            return
        if self._email_down(db):
            return
        while self._sent and now - self._sent[0] >= timedelta(hours=1):
            self._sent.popleft()
        if len(self._sent) >= MAX_PER_HOUR:
            return
        new = list(db.scalars(select(Incident).where(Incident.closed_at.is_(None), Incident.down_sent.is_(False))
                              .order_by(Incident.opened_at, Incident.id)))
        ended = list(db.scalars(select(Incident).where(Incident.closed_at.is_not(None),
                                                       Incident.recovered_sent.is_(False))
                                .order_by(Incident.closed_at, Incident.id)))
        still = list(db.scalars(select(Incident).where(Incident.closed_at.is_(None), Incident.down_sent.is_(True))
                                .order_by(Incident.opened_at, Incident.id))) if self._reminder_due else []
        if not (new or ended or still):
            self._reminder_due = False
            return
        notice = _notice(new, still, ended, now)
        try:
            results = self._notify(db, notice)
        except Exception:  # a broken sender must never stop the checks
            log.exception("Alerts: sending %r failed", notice.subject)
            results = None
        # No active super admin at all means nobody to tell: that's not worth holding on to.
        if results is None or (results and not any(ok for _, ok, _ in results)):
            self._retry_at = now + RETRY_AFTER
            log.warning("Alerts: %r reached nobody; trying again from %s", notice.subject, self._retry_at)
            return
        for incident in new:
            incident.down_sent = True
        for incident in ended:
            incident.down_sent = incident.recovered_sent = True
        for incident in still:
            incident.last_reminded_at = now
        self._reminder_due = False
        self._retry_at = None
        self._sent.append(now)
        db.commit()
