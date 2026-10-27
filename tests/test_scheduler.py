import asyncio
import logging
from datetime import datetime, time, timedelta

from sqlalchemy.orm import sessionmaker

from backend.models import SystemSetting
from backend.services.scheduler import Job, Scheduler


class Clock:
    def __init__(self, start: datetime):
        self.t = start

    def __call__(self) -> datetime:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += timedelta(seconds=seconds)


async def tick(sched: Scheduler) -> None:
    await sched.run_due()
    await sched.drain()


def make(engine, tmp_path, clock, lock="s.lock") -> Scheduler:
    return Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / lock, now=clock)


def test_every_job_runs_on_interval(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    calls = []
    sched.add(Job("ping", lambda: calls.append(clock()), every=timedelta(seconds=60)))

    async def go():
        assert await sched.start() is True
        await tick(sched)  # the first round
        await tick(sched)  # nothing due yet
        clock.advance(60)
        await tick(sched)
        clock.advance(60)
        await tick(sched)
        await sched.stop()

    asyncio.run(go())
    assert [c.second + 60 * c.minute for c in calls] == [0, 60, 120]


def test_daily_job_catches_up_once(engine, tmp_path):
    with sessionmaker(bind=engine)() as db:
        db.add(SystemSetting(key="job:nightly", value={"last_run_at": "2026-10-25T02:30:00"}))
        db.commit()
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    calls = []

    async def go(name):
        sched = make(engine, tmp_path, clock, lock=name)
        sched.add(Job("nightly", lambda: calls.append(clock()), daily_at=time(2, 30)))
        await sched.start()
        await tick(sched)
        status = sched.status()[0]
        await sched.stop()
        return status

    status = asyncio.run(go("a.lock"))
    assert len(calls) == 1
    assert status.next_run_at == datetime(2026, 10, 27, 2, 30)
    with sessionmaker(bind=engine)() as db:
        assert db.get(SystemSetting, "job:nightly").value["last_run_at"] == "2026-10-26T09:00:00"
    clock.advance(30)
    asyncio.run(go("b.lock"))  # a restart right after
    assert len(calls) == 1


def test_job_error_isolated(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    ran = []

    def boom():
        raise RuntimeError("broken")

    async def fine():
        ran.append(1)

    sched.add(Job("boom", boom, every=timedelta(minutes=1)))
    sched.add(Job("fine", fine, every=timedelta(minutes=1)))

    async def go():
        await sched.start()
        await tick(sched)
        clock.advance(60)
        await tick(sched)
        await sched.stop()

    asyncio.run(go())
    assert ran == [1, 1]
    by_name = {s.name: s for s in sched.status()}
    assert by_name["boom"].last_ok is False
    assert by_name["fine"].last_ok is True


def test_second_process_runs_nothing(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    first, second = make(engine, tmp_path, clock), make(engine, tmp_path, clock)
    calls = []
    second.add(Job("ping", lambda: calls.append(1), every=timedelta(minutes=1)))

    async def go():
        assert await first.start() is True
        assert await second.start() is False
        await tick(second)
        await first.stop()

    asyncio.run(go())
    assert calls == []


def test_retention_runs_through_scheduler(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    sched = make(engine, tmp_path, Clock(datetime(2026, 10, 26, 9, 0, 0)))
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main.monitors, "jobs", lambda *_: [])  # the outage checks would reach out (Gemini)
    for _ in range(2):  # an app started twice in one process registers the job once
        with TestClient(main.create_app()):
            pass
    jobs = [j for j in sched.jobs if j.name == "retention"]
    assert len(jobs) == 1 and jobs[0].every == timedelta(hours=1)


def test_async_job_runs(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    calls = []

    async def work():
        calls.append(1)

    sched.add(Job("async", work, every=timedelta(minutes=1)))

    async def go():
        await sched.start()
        await tick(sched)
        await sched.stop()

    asyncio.run(go())
    assert calls == [1] and sched.status()[0].last_ok is True


def test_start_returns_before_a_slow_first_job_finishes(engine, tmp_path):
    sched = make(engine, tmp_path, Clock(datetime(2026, 10, 26, 9, 0, 0)))
    started, release = [], None

    async def go():
        nonlocal release
        release = asyncio.Event()

        async def slow():
            started.append(1)
            await release.wait()

        sched.add(Job("slow", slow, every=timedelta(minutes=1)))
        assert await sched.start() is True  # returned although slow() hasn't finished
        await asyncio.sleep(0.05)
        assert started == [1] and not release.is_set()
        release.set()
        await sched.drain()
        await sched.stop()

    asyncio.run(go())


def test_job_longer_than_its_interval_is_not_started_twice(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    started = []

    async def go():
        release = asyncio.Event()

        async def slow():
            started.append(clock())
            await release.wait()

        sched.add(Job("slow", slow, every=timedelta(seconds=60)))
        await sched.start()
        await sched.run_due()
        await asyncio.sleep(0)
        clock.advance(60)
        await sched.run_due()  # still running: skipped
        await asyncio.sleep(0)
        assert len(started) == 1
        release.set()
        await sched.drain()
        clock.advance(60)
        await tick(sched)  # finished, so the next round runs
        await sched.stop()

    asyncio.run(go())
    assert len(started) == 2


def test_a_slow_job_does_not_hold_up_another(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    fast = []

    async def go():
        release = asyncio.Event()

        async def hung():
            await release.wait()

        sched.add(Job("hung", hung, every=timedelta(seconds=60)))

        async def quick():
            fast.append(clock())

        sched.add(Job("fast", quick, every=timedelta(seconds=60)))
        await sched.start()
        await sched.run_due()
        await asyncio.sleep(0.05)
        for _ in range(3):
            clock.advance(60)
            await sched.run_due()
            await asyncio.sleep(0.05)
        release.set()
        await sched.stop()

    asyncio.run(go())
    assert len(fast) == 4


def test_stop_cancels_the_loop_and_releases_the_lock(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    first, second = make(engine, tmp_path, clock), make(engine, tmp_path, clock)

    async def go():
        assert await first.start() is True
        loop_task = first._task
        assert await second.start() is False
        await first.stop()
        assert loop_task.done()
        assert await second.start() is True
        await second.stop()

    asyncio.run(go())


def test_loop_survives_an_error_in_a_round(engine, tmp_path, monkeypatch, caplog):
    from backend.services import scheduler as mod

    monkeypatch.setattr(mod, "TICK_SECONDS", 0.01)
    sched = make(engine, tmp_path, Clock(datetime(2026, 10, 26, 9, 0, 0)))
    rounds = []

    async def flaky():
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError("database is locked")

    monkeypatch.setattr(sched, "run_due", flaky)

    async def go():
        await sched.start()
        await asyncio.sleep(0.1)
        await sched.stop()

    with caplog.at_level(logging.ERROR):
        asyncio.run(go())
    assert len(rounds) >= 2


def test_daily_job_that_never_ran_waits_for_its_time(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    calls = []
    sched.add(Job("nightly", lambda: calls.append(1), daily_at=time(2, 30)))

    async def go():
        await sched.start()
        await tick(sched)
        assert calls == []
        assert sched.status()[0].next_run_at == datetime(2026, 10, 27, 2, 30)
        clock.t = datetime(2026, 10, 27, 2, 31)
        await tick(sched)
        await sched.stop()

    asyncio.run(go())
    assert calls == [1]


def test_interval_pace_follows_the_plan_not_the_tick(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    ran = []
    sched.add(Job("monitor", lambda: ran.append(clock()), every=timedelta(seconds=60)))

    async def go():
        await sched.start()
        await tick(sched)  # 0
        clock.advance(80)  # a late tick
        await tick(sched)  # runs the 60 s slot
        assert sched.status()[0].next_run_at == datetime(2026, 10, 26, 9, 2, 0)  # 120 s, not 140 s
        clock.advance(40)
        await tick(sched)
        await sched.stop()

    asyncio.run(go())
    assert len(ran) == 3


def test_unopenable_lock_file_means_no_jobs_and_a_reason(engine, tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")  # a file where the lock's folder should be
    sched = Scheduler(sessionmaker(bind=engine), lock_path=blocker / "scheduler.lock",
                      now=Clock(datetime(2026, 10, 26, 9, 0, 0)))
    calls = []
    sched.add(Job("ping", lambda: calls.append(1), every=timedelta(minutes=1)))

    async def go():
        with caplog.at_level(logging.ERROR):
            assert await sched.start() is False
        await tick(sched)

    asyncio.run(go())
    assert calls == []
    assert "lock file" in sched.status()[0].note
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_the_lock_works_without_fcntl_as_on_windows(engine, tmp_path, monkeypatch):
    """Windows has no fcntl (the packaged app runs there too): the lock is the file's first byte, locked with msvcrt,
    which no other handle can take while it is held."""
    import os

    import backend.services.scheduler as module

    held: dict[int, int] = {}

    class FakeMsvcrt:
        LK_NBLCK = 2

        @staticmethod
        def locking(fd: int, mode: int, nbytes: int) -> None:
            assert (mode, nbytes, os.lseek(fd, 0, os.SEEK_CUR)) == (FakeMsvcrt.LK_NBLCK, 1, 0)
            inode = os.fstat(fd).st_ino
            if held.get(inode, fd) != fd:
                raise PermissionError(13, "locked by another handle")
            held[inode] = fd

    monkeypatch.setattr(module, "fcntl", None)
    monkeypatch.setattr(module, "msvcrt", FakeMsvcrt, raising=False)
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    first, second = make(engine, tmp_path, clock), make(engine, tmp_path, clock)

    async def go():
        assert await first.start() is True
        assert await second.start() is False
        await first.stop()

    asyncio.run(go())
    assert len(held) == 1
