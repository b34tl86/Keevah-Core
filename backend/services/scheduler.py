"""One place for the platform's timed jobs (retention, outage checks, backups, clean-ups).

Jobs run in this process only: a lock file means that when several workers start, one of them runs the jobs and
the rest run none. A job raising is logged and shown in `status()`; it never stops the others. Daily times are
server local time. A daily job that was missed (the server was off at its time) runs once on the next start.
"""
import asyncio
import fcntl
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

log = logging.getLogger(__name__)

TICK_SECONDS = 30  # the longest the loop sleeps; a job is never more than this late


@dataclass
class Job:
    name: str
    run: Callable[[], Any]
    every: timedelta | None = None
    daily_at: time | None = None


@dataclass
class JobStatus:
    name: str
    last_run_at: datetime | None
    last_ok: bool | None
    next_run_at: datetime | None


@dataclass
class _State:
    last_run_at: datetime | None = None
    last_ok: bool | None = None
    next_run_at: datetime | None = None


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
        self._task: asyncio.Task | None = None

    @property
    def jobs(self) -> list[Job]:
        return list(self._jobs)

    def add(self, job: Job) -> None:
        if (job.every is None) == (job.daily_at is None):
            raise ValueError(f"Job {job.name!r} needs exactly one of every or daily_at")
        if any(j.name == job.name for j in self._jobs):
            raise ValueError(f"Job {job.name!r} is already registered")
        self._jobs.append(job)
        self._state[job.name] = _State()

    def status(self) -> list[JobStatus]:
        return [JobStatus(j.name, s.last_run_at, s.last_ok, s.next_run_at)
                for j in self._jobs for s in [self._state[j.name]]]

    def _acquire_lock(self) -> bool:
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self._lock_path, "a+")  # noqa: SIM115  (held for the process's life)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._lock_file = handle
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
        """Take the lock and start running jobs. False, and nothing runs, when another process holds the lock."""
        if self._task is not None:
            return True
        if not self._acquire_lock():
            log.info("Scheduler: another process runs the jobs; this one runs none")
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
                state.next_run_at = _next_daily(last or now, job.daily_at)
        await self.run_due()
        self._task = asyncio.create_task(self._loop())
        return True

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self._lock_file is not None:
            self._lock_file.close()  # closing releases the flock
            self._lock_file = None

    async def run_due(self) -> None:
        """Run every job whose time has come. Without the lock (or before start) nothing is due."""
        if self._lock_file is None:
            return
        for job in self._jobs:
            state = self._state[job.name]
            now = self._now()
            if state.next_run_at is None or state.next_run_at > now:
                continue
            await self._run(job, state, now)

    async def _run(self, job: Job, state: _State, now: datetime) -> None:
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
        state.last_run_at = now
        # A failed job waits for its next time like a good one; it does not retry in a tight loop.
        state.next_run_at = now + job.every if job.every is not None else _next_daily(now, job.daily_at)
        if job.daily_at is not None:
            self._store_last_run(job.name, now)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self.run_due()
            except Exception:
                log.exception("Scheduler: a round failed")


scheduler = Scheduler(SessionLocal, lock_path=Path(settings.scheduler_lock_file))
