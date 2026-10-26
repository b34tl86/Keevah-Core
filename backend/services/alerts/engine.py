"""Turns check results into incidents and alert emails to the super admins, without storms.

- A problem opens after two failed checks in a row and closes after two good ones. Nothing repeats while it stays
  down, so a check that wobbles (down, up once, down) stays one incident.
- A check that flaps sends one "Down" and one "Resolved". "Resolved" waits until the check's own results show 15
  minutes of good results in a row, counted from the one that closed the incident: never while its latest result
  is a failure, and a failure in those 15 minutes starts them again (from the second good result after it). It's
  judged from that check's results, not the clock, so another check reporting in the same moment can't release
  it. Failing again (two in a row) while it still waits opens that same incident again, with no new "Down". Once
  its "Resolved" has gone out, the incident is over: a new failure is a new incident, with its own "Down".
- Every change from one call to `observe` goes into one notice.
- At most 12 notices go out in any rolling hour, and none in the first two minutes after start.
- While the email server itself is down nothing is tried; its "resolved" line says when it was down.
- One reminder a day while anything is open: at 09:00 server time (`remind`, run by the scheduler), for every open
  incident the super admins were last told about (its "down" or a reminder) at least 12 hours before that 09:00.

What hasn't gone out yet is kept on the incident rows (closed_at / down_sent / recovered_sent / last_reminded_at /
steady_since), not in memory, so it goes out with the next notice that can be sent, after a restart too. Counts
of results in a row live in memory: after a restart a check needs two results in a row again before anything
changes, and an incident that was open stays open without a second "down". A held "Resolved" whose check hasn't
reported since the restart goes by the clock, from steady_since (cleared by a failure before the restart).

Delivery is at least once: a notice is marked sent only after it went out, so if saving that mark fails (the error
is logged) the same lines go out again with the next notice.

Every method blocks (database, SMTP): call them from a thread in async code.
"""
import logging
import threading
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo

from sqlalchemy import func, select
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
REMIND_AT = time(9, 0)  # server local time
REMIND_GAP = timedelta(hours=12)  # a reminder only when the last word about the incident is at least this old
# Failing again this soon after closing, while its "Resolved" is still held back, opens the same incident again.
REOPEN_WITHIN = timedelta(minutes=60)
RECOVERY_HOLD = timedelta(minutes=15)  # "Resolved" waits for this long of good results from the one that closed it
EMAIL_KEY = "email"  # the email server's own check: while it's down, nothing can be emailed
TITLE_MAX, DETAIL_MAX = 300, 2000
# `forget` closes an incident with this at the start of its detail, so the notice says "No longer watched", not
# "Resolved". Only `forget` writes it, and nothing changes a closed incident's detail afterwards.
UNWATCHED = "No longer watched"


@dataclass(frozen=True)
class Observation:
    key: str  # "telephony", "asterisk", "gemini", "email", "backup", "line:<tenant_id>"
    tenant_id: int | None
    ok: bool
    title: str  # the problem, as an incident's title: "Telephony service isn't answering"
    detail: str


@dataclass
class _Run:
    """The latest results in a row for one check: all good or all failed, how many, since when, and the last one."""
    ok: bool
    count: int
    since: datetime
    last: datetime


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


def _unwatched(i: Incident) -> bool:
    return i.detail.startswith(f"{UNWATCHED}: ")


def _down_line(i: Incident) -> str:
    return f"Down · {i.title}, since {_when(i.opened_at)} UTC." + (f" {i.detail}" if i.detail else "")


def _still_line(i: Incident, now: datetime) -> str:
    return (f"Still down · {i.title}, since {_when(i.opened_at)} UTC ({_duration(i.opened_at, now)})."
            + (f" {i.detail}" if i.detail else ""))


def _resolved_line(i: Incident) -> str:
    unsent = ", so alerts couldn't be emailed" if i.key == EMAIL_KEY else ""
    return (f"Resolved · {i.title}. It was down from {_when(i.opened_at)} to {_when(i.closed_at)} UTC "
            f"({_duration(i.opened_at, i.closed_at)}){unsent}.")


def _unwatched_line(i: Incident) -> str:
    why = i.detail[len(UNWATCHED) + 2:].rstrip(".")
    return f"{UNWATCHED} · {i.title}: {why}."


def _notice(new: list[Incident], still: list[Incident], ended: list[Incident], now: datetime) -> Notice:
    resolved = [i for i in ended if not _unwatched(i)]
    unwatched = [i for i in ended if _unwatched(i)]
    critical = bool(new or still)
    items = ([("Down", i) for i in new] + [("Still down", i) for i in still] + [("Resolved", i) for i in resolved]
             + [(UNWATCHED, i) for i in unwatched])
    if len(items) == 1:
        word, only = items[0]
        text = only.title if word == "Down" else f"{word} · {only.title}"
    else:
        counts = [(len(new), "down"), (len(still), "still down"), (len(resolved), "resolved"),
                  (len(unwatched), UNWATCHED.lower())]
        text = ", ".join(f"{n} {word}" for n, word in counts if n)
    lines = [*map(_down_line, new), *(_still_line(i, now) for i in still), *map(_resolved_line, resolved),
             *map(_unwatched_line, unwatched)]
    if len(lines) > MAX_LINES:
        lines = [*lines[:MAX_LINES], f"And {len(lines) - MAX_LINES} more: see the System page."]
    return Notice(subject=("Keevah: Critical · " if critical else "Keevah: ") + text, lines=lines,
                  severity="critical" if critical else "info", link=public_url("/system"))


def _same_tenant(tenant_id: int | None):
    return Incident.tenant_id.is_(None) if tenant_id is None else Incident.tenant_id == tenant_id


def _followed():
    """Incidents still being followed: open, or closed with their "Resolved" (or "No longer watched") not sent."""
    return Incident.closed_at.is_(None) | Incident.recovered_sent.is_(False)


class AlertEngine:
    def __init__(self, session_factory: Callable[[], Session], notify=notify_operators,
                 now: Callable[[], datetime] = utcnow, tz: tzinfo | None = None):
        """`now` gives naive UTC, like every stored time; `tz` is the zone of the 09:00 reminder (None: the
        server's own, as the scheduler uses)."""
        self._session_factory, self._notify, self._now, self._tz = session_factory, notify, now, tz
        self._started = now()
        self._lock = threading.Lock()  # monitors report from several threads at once
        self._runs: dict[tuple[str, int | None], _Run] = {}
        self._sent: deque[datetime] = deque()  # when each notice of the last hour went out
        self._retry_at: datetime | None = None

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
        """The daily reminder (scheduled at 09:00): send what is due now. Whether a reminder is due comes from the
        incidents themselves, so one held back (quiet start, the hourly cap, email down) goes out with the next
        notice that can be sent, after a restart too."""
        with self._lock, self._session_factory() as db:
            self._flush(db, self._now())

    def forget(self, key: str, tenant_id: int | None = None, why: str = "not set up any more") -> None:
        """Stop watching a check (not set up any more, organisation deactivated). Its open incident closes, and one
        whose "Resolved" was still held back can't be judged any more: if the super admins were told it was down,
        the next notice says it's no longer watched."""
        with self._lock, self._session_factory() as db:
            self._runs.pop((key, tenant_id), None)
            now = self._now()
            for incident in db.scalars(select(Incident).where(Incident.key == key, _same_tenant(tenant_id),
                                                              _followed())):
                if incident.closed_at is None:
                    incident.closed_at = now
                elif _unwatched(incident):
                    continue
                incident.detail = f"{UNWATCHED}: {why}"[:DETAIL_MAX]
                incident.steady_since = None
                if not incident.down_sent:  # nobody heard about it: nothing to say now either
                    incident.down_sent = incident.recovered_sent = True
            db.commit()

    def open_keys(self, prefix: str = "") -> set[tuple[str, int | None]]:
        """Checks with an incident still open, or whose "Resolved" is still held back."""
        with self._session_factory() as db:
            rows = db.execute(select(Incident.key, Incident.tenant_id, Incident.detail).where(
                _followed(), Incident.key.startswith(prefix, autoescape=True)))
            return {(key, tenant_id) for key, tenant_id, detail in rows if not detail.startswith(f"{UNWATCHED}: ")}

    def _record(self, db: Session, observations: list[Observation], now: datetime) -> None:
        open_: dict[tuple[str, int | None], Incident] = {}
        held: dict[tuple[str, int | None], list[Incident]] = {}  # closed, "Resolved" not yet sent
        for i in db.scalars(select(Incident).where(_followed())):
            if i.closed_at is None:
                open_[(i.key, i.tenant_id)] = i
            elif not _unwatched(i):
                held.setdefault((i.key, i.tenant_id), []).append(i)
        for obs in observations:
            ident = (obs.key, obs.tenant_id)
            run = self._runs.get(ident)
            if run is None or run.ok != obs.ok:
                run = self._runs[ident] = _Run(obs.ok, 0, now, now)
            run.count += 1
            run.last = now
            for waiting in held.get(ident, []):
                if not obs.ok:
                    waiting.steady_since = None  # a failure starts its 15 good minutes again
                elif waiting.steady_since is None and run.count >= OKS_TO_CLOSE:
                    waiting.steady_since = now  # good again, two in a row: they start from here
            incident = open_.get(ident)
            if not obs.ok:
                if incident is not None:  # still down: keep the latest words, say nothing
                    incident.title, incident.detail = obs.title[:TITLE_MAX], obs.detail[:DETAIL_MAX]
                elif run.count >= FAILS_TO_OPEN:
                    incident = self._recently_closed(db, obs, now)
                    if incident is not None:  # flapping: the same incident again, with no second "Down"
                        # (and its held-back "Resolved" never goes out for the minutes it was up)
                        incident.closed_at = None
                        incident.title, incident.detail = obs.title[:TITLE_MAX], obs.detail[:DETAIL_MAX]
                    else:
                        incident = Incident(key=obs.key, tenant_id=obs.tenant_id, title=obs.title[:TITLE_MAX],
                                            detail=obs.detail[:DETAIL_MAX], opened_at=run.since)
                        db.add(incident)
                    open_[ident] = incident
            elif incident is not None and run.count >= OKS_TO_CLOSE:
                incident.closed_at = run.since  # when it came back, for the "Resolved" line
                incident.steady_since = now  # the result that closes it: the 15 minutes count from here
                del open_[ident]

    def _recently_closed(self, db: Session, obs: Observation, now: datetime) -> Incident | None:
        """The check's latest incident, when it recovered less than an hour ago and its "Resolved" hasn't gone out
        yet. Once the super admins were told it's resolved (or no longer watched), it's over: a new failure is a
        new incident, so they're told it's down again."""
        latest = db.scalar(select(Incident).where(Incident.key == obs.key, _same_tenant(obs.tenant_id),
                                                  Incident.closed_at.is_not(None))
                           .order_by(Incident.closed_at.desc(), Incident.id.desc()).limit(1))
        if (latest is None or latest.recovered_sent or _unwatched(latest)
                or now - latest.closed_at >= REOPEN_WITHIN):
            return None
        return latest

    def _held_long_enough(self, incident: Incident, now: datetime) -> bool:
        """Whether a closed incident's "Resolved" can go: its check's own results have been good for 15 minutes
        from the one that closed it (or confirmed it good again after a failure), and its latest result isn't a
        failure. Not heard from since a restart, the clock decides from the same moment."""
        if incident.steady_since is None:
            return False
        run = self._runs.get((incident.key, incident.tenant_id))
        if run is None:
            return now - incident.steady_since >= RECOVERY_HOLD
        return run.ok and run.last - incident.steady_since >= RECOVERY_HOLD

    def _last_reminder_time(self, now: datetime) -> datetime:
        """The latest REMIND_AT at or before `now`, in the reminder's zone, as naive UTC."""
        local_now = now.replace(tzinfo=UTC).astimezone(self._tz)
        at = local_now.replace(hour=REMIND_AT.hour, minute=REMIND_AT.minute, second=0, microsecond=0)
        if at > local_now:
            at -= timedelta(days=1)
        return at.astimezone(UTC).replace(tzinfo=None)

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
        is_open = Incident.closed_at.is_(None)
        new = list(db.scalars(select(Incident).where(is_open, Incident.down_sent.is_(False))
                              .order_by(Incident.opened_at, Incident.id)))
        # Closed and not yet said: "No longer watched" at once, "Resolved" once it has held for 15 good minutes.
        ended = [i for i in db.scalars(select(Incident).where(Incident.closed_at.is_not(None),
                                                              Incident.recovered_sent.is_(False))
                                       .order_by(Incident.closed_at, Incident.id))
                 if _unwatched(i) or self._held_long_enough(i, now)]
        # Due a reminder: open, already told, and last told (the "down" or a reminder) at least 12 hours before the
        # latest 09:00. Measured from that 09:00, not from now, so a reminder held back still goes out late, but
        # one never falls due in the evening.
        last_told = func.coalesce(Incident.last_reminded_at, Incident.opened_at)
        still = list(db.scalars(select(Incident).where(is_open, Incident.down_sent.is_(True),
                                                       last_told <= self._last_reminder_time(now) - REMIND_GAP)
                                .order_by(Incident.opened_at, Incident.id)))
        if not (new or ended or still):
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
        self._sent.append(now)
        self._retry_at = None
        for incident in new:
            incident.down_sent = True
            incident.last_reminded_at = now  # told today: the next reminder is the next 09:00 after this
        for incident in ended:
            incident.down_sent = incident.recovered_sent = True
        for incident in still:
            incident.last_reminded_at = now
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            log.exception("Alerts: %r went out but couldn't be marked as sent; its lines may go out again",
                          notice.subject)
