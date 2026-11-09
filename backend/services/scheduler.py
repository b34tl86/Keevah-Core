"""One place for the platform's timed jobs (retention, outage checks, backups, clean-ups).

Jobs run in this process only: a lock file means that when several workers start, one of them runs the jobs and
the rest run none. A job raising is logged and shown in `status()`; it never stops the others. Daily times are
server local time. A daily job that was missed (the server was off at its time) runs once on the next start.
A job with a `plan` (weekly, monthly, in a time zone: the backups) works like a daily one, its next time coming from
the plan; `reschedule` swaps the plan in while running, so a saved schedule applies without a restart.
"""
import asyncio
import inspect
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from backend.config import settings
from backend.database import SessionLocal
from backend.models import SystemSetting

try:
    import fcntl
except ImportError:  # Windows: the lock file's first byte, locked with msvcrt
    fcntl = None
    import msvcrt

log = logging.getLogger(__name__)

TICK_SECONDS = 5  # the longest the loop sleeps; a job is never more than this late


def _lock_exclusively(handle) -> None:
    """Raises OSError while another process (or handle) holds it. Closing the handle releases it."""
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)


@dataclass
class Job:
    name: str
    run: Callable[[], Any]
    every: timedelta | None = None
    daily_at: time | None = None
    # The first run strictly after a time (naive server local time): for schedules daily_at can't express.
    plan: Callable[[datetime], datetime] | None = None

    def next_after(self, after: datetime) -> datetime:
        return self.plan(after) if self.plan is not None else _next_daily(after, self.daily_at)


@dataclass
class JobStatus:
    name: str
    last_run_at: datetime | None
    last_ok: bool | None
    next_run_at: datetime | None
    note: str | None = None  # why nothing is scheduled (another process holds the lock, the lock file can't be opened)


@dataclass
class _State:
    last_run_at: datetime | None = None
    last_ok: bool | None = None
    next_run_at: datetime | None = None
    task: asyncio.Task | None = None


def _next_daily(after: datetime, at: time) -> datetime:
    """The first occurrence of `at` strictly after `after`."""
    candidate = datetime.combine(after.date(), at)
    return candidate if candidate > after else candidate + timedelta(days=1)


class Scheduler:
    def __init__(self, session_factory, *, lock_path: Path, now: Callable[[], datetime] = datetime.now):
        self._session_factory = session_factory
        self._lock_path = Path(lock_path)
        self._now = now
        self._jobs: list[Job] = []
        self._state: dict[str, _State] = {}
        self._lock_file = None
        self._lock_note: str | None = None
        self._task: asyncio.Task | None = None

    @property
    def jobs(self) -> list[Job]:
        return list(self._jobs)

    def add(self, job: Job) -> None:
        """Register a job. Registering a name again replaces the job (an app started twice in one process)."""
        if sum(x is not None for x in (job.every, job.daily_at, job.plan)) != 1:
            raise ValueError(f"Job {job.name!r} needs exactly one of every, daily_at or plan")
        for i, existing in enumerate(self._jobs):
            if existing.name == job.name:
                self._jobs[i] = job
                return
        self._jobs.append(job)
        self._state[job.name] = _State()

    def reschedule(self, name: str, plan: Callable[[datetime], datetime]) -> bool:
        """Give a timed job a new plan; once started, its next run moves at once (never a catch-up run). False when
        there's no such job."""
        for i, job in enumerate(self._jobs):
            if job.name == name and job.every is None:
                self._jobs[i] = Job(job.name, job.run, plan=plan)
                state = self._state[name]
                if state.next_run_at is not None:
                    state.next_run_at = plan(self._now())
                return True
        return False

    def status(self) -> list[JobStatus]:
        note = None if self._lock_file is not None else (self._lock_note or "Not started")
        return [JobStatus(j.name, s.last_run_at, s.last_ok, s.next_run_at, note)
                for j in self._jobs for s in [self._state[j.name]]]

    def _acquire_lock(self) -> bool:
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self._lock_path, "a+")  # noqa: SIM115  (held for the process's life)
        except OSError as exc:
            log.error("Scheduler: can't open the lock file %s, so no timed jobs will run: %s", self._lock_path, exc)
            self._lock_note = f"Couldn't open the lock file: {exc}"
            return False
        try:
            _lock_exclusively(handle)
        except OSError:
            handle.close()
            log.info("Scheduler: another process runs the jobs; this one runs none")
            self._lock_note = "Another process runs the timed jobs"
            return False
        self._lock_file = handle
        self._lock_note = None
        return True

    def _load_last_run(self, name: str) -> datetime | None:
        with self._session_factory() as db:
            row = db.get(SystemSetting, f"job:{name}")
            raw = row.value.get("last_run_at") if row else None
        try:
            return datetime.fromisoformat(raw) if raw else None
        except (TypeError, ValueError):
            return None

    def _store_last_run(self, name: str, when: datetime) -> None:
        try:
            with self._session_factory() as db:
                value = {"last_run_at": when.isoformat()}
                row = db.get(SystemSetting, f"job:{name}")
                if row:
                    row.value = value
                else:
                    db.add(SystemSetting(key=f"job:{name}", value=value))
                db.commit()
        except Exception:
            log.exception("Scheduler: couldn't save the last run of %s", name)

    async def start(self) -> bool:
        """Take the lock, set the schedule and start the loop, then return: jobs run in the background, so a slow
        first run never holds up startup. False, and nothing runs, when the lock can't be taken."""
        if self._task is not None:
            return True
        if not self._acquire_lock():
            return False
        now = self._now()
        for job in self._jobs:
            state = self._state[job.name]
            if job.every is not None:
                state.next_run_at = now  # an interval job runs at start, then every interval
            else:
                last = self._load_last_run(job.name)
                state.last_run_at = last
                # Never run before: wait for the next daily time. Missed while off: catch up once, now.
                state.next_run_at = job.next_after(last or now)
        self._task = asyncio.create_task(self._loop())
        return True

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        running = [s.task for s in self._state.values() if s.task is not None and not s.task.done()]
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        if self._lock_file is not None:
            self._lock_file.close()  # closing releases the flock
            self._lock_file = None

    async def run_due(self) -> None:
        """Start every job whose time has come, each as its own task. A job still running from its last start is
        skipped, not started twice. Without the lock (or before start) nothing is due."""
        if self._lock_file is None:
            return
        for job in self._jobs:
            state = self._state[job.name]
            now = self._now()
            if state.next_run_at is None or state.next_run_at > now:
                continue
            due = state.next_run_at
            # From the planned time, not from when this tick happened, so a 60 s job keeps a steady 60 s pace;
            # a job that fell far behind restarts its pace from now rather than running in a burst.
            if job.every is not None:
                state.next_run_at = due + job.every if due + job.every > now else now + job.every
            else:
                state.next_run_at = job.next_after(now)
            if state.task is not None and not state.task.done():
                log.warning("Scheduler: %s is still running; skipping this round", job.name)
                continue
            if job.every is None:
                self._store_last_run(job.name, now)
            state.task = asyncio.create_task(self._run(job, state, now))

    async def drain(self) -> None:
        """Wait for the jobs running now to finish."""
        tasks = [s.task for s in self._state.values() if s.task is not None and not s.task.done()]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, job: Job, state: _State, started: datetime) -> None:
        try:
            if inspect.iscoroutinefunction(job.run):
                await job.run()
            else:
                result = await asyncio.to_thread(job.run)
                if inspect.isawaitable(result):
                    await result
            state.last_ok = True
        except Exception:
            log.exception("Scheduler: job %s failed", job.name)
            state.last_ok = False
        state.last_run_at = started

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_due()
            except Exception:
                log.exception("Scheduler: a round failed")
            await asyncio.sleep(TICK_SECONDS)


scheduler = Scheduler(SessionLocal, lock_path=Path(settings.scheduler_lock_file))
