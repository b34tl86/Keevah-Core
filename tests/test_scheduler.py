import asyncio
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


def make(engine, tmp_path, clock, lock="s.lock") -> Scheduler:
    return Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / lock, now=clock)


def test_every_job_runs_on_interval(engine, tmp_path):
    clock = Clock(datetime(2026, 10, 26, 9, 0, 0))
    sched = make(engine, tmp_path, clock)
    calls = []
    sched.add(Job("ping", lambda: calls.append(clock()), every=timedelta(seconds=60)))

    async def go():
        assert await sched.start() is True
        await sched.run_due()  # nothing due yet
        clock.advance(60)
        await sched.run_due()
        clock.advance(60)
        await sched.run_due()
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
        clock.advance(60)
        await sched.run_due()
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
        await second.run_due()
        await first.stop()

    asyncio.run(go())
    assert calls == []


def test_retention_runs_through_scheduler(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    sched = make(engine, tmp_path, Clock(datetime(2026, 10, 26, 9, 0, 0)))
    monkeypatch.setattr(main, "scheduler", sched)
    with TestClient(main.create_app()):
        job = next(j for j in sched.jobs if j.name == "retention")
        assert job.every == timedelta(hours=1)
