import asyncio
import dataclasses
import os
import time

import pytest

import tests.report_worker_targets as targets
from backend.services.reports.render import RenderOutcome, RenderSpec
from backend.services.reports.worker import PoolStopped, RenderCrashed, RenderPool, RenderTimeout

SPEC = RenderSpec(tenant_id=1, user_id=1, membership_id=None, report_key="pid", template_id=None,
                  request_json="{}", fmt="csv", row_cap=10, epoch=0, mask_forced=False, fingerprint="x")


async def until(condition, seconds=30):
    for _ in range(int(seconds * 10)):
        if condition():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


async def test_render_runs_in_a_spawned_child(tmp_path):
    pool = RenderPool(target=targets.dispatch)
    pool.start()
    try:
        assert await asyncio.wait_for(pool.run(SPEC, tmp_path / "f"), 60) == RenderOutcome(1, False)
    finally:
        pool.stop()
    pid, method = (tmp_path / "f").read_text().split()
    assert int(pid) != os.getpid() and method == "spawn"


async def test_stop_ends_a_running_render_within_2_seconds_and_nothing_restarts_the_pool(tmp_path):
    pool = RenderPool(target=targets.dispatch)
    pool.start()
    task = asyncio.create_task(pool.run(dataclasses.replace(SPEC, report_key="slow"), tmp_path / "f"))
    await until(lambda: (tmp_path / "f").exists())
    children, began = pool.processes(), time.monotonic()
    pool.stop()
    assert time.monotonic() - began < 2 and children and not any(p.is_alive() for p in children)
    with pytest.raises(PoolStopped):
        await asyncio.wait_for(task, 30)
    assert not pool.started and pool.processes() == []  # run did not bring the pool back (Q10)
    with pytest.raises(PoolStopped):
        await pool.run(SPEC, tmp_path / "g")
    pool.stop()  # idempotent


async def test_a_render_over_the_time_limit_is_ended_and_the_pool_starts_again(tmp_path):
    pool = RenderPool(target=targets.dispatch, timeout=8)  # the child's start-up fits inside 8 s
    pool.start()
    try:
        task = asyncio.create_task(pool.run(dataclasses.replace(SPEC, report_key="slow"), tmp_path / "slow"))
        await until(lambda: (tmp_path / "slow").exists())
        children = pool.processes()
        with pytest.raises(RenderTimeout):
            await asyncio.wait_for(task, 30)
        assert children and not any(p.is_alive() for p in children)
        pool._timeout = 60  # the fresh pool's cold start must not race the 8 s limit
        assert (await asyncio.wait_for(pool.run(SPEC, tmp_path / "f"), 90)).rows == 1
    finally:
        pool.stop()


async def test_a_timeout_raised_by_the_build_is_not_a_render_timeout(tmp_path):
    pool = RenderPool(target=targets.dispatch)
    pool.start()
    try:
        assert (await asyncio.wait_for(pool.run(SPEC, tmp_path / "f"), 60)).rows == 1
        children = pool.processes()
        with pytest.raises(TimeoutError) as caught:
            await asyncio.wait_for(pool.run(dataclasses.replace(SPEC, report_key="timeout"), tmp_path / "x"), 60)
        assert not isinstance(caught.value, RenderTimeout)
        assert pool.processes() == children and all(p.is_alive() for p in children)  # no restart
    finally:
        pool.stop()


async def test_a_crashed_child_gives_a_fresh_pool(tmp_path):
    pool = RenderPool(target=targets.dispatch)
    pool.start()
    try:
        with pytest.raises(RenderCrashed):
            await asyncio.wait_for(pool.run(dataclasses.replace(SPEC, report_key="crash"), tmp_path / "x"), 60)
        assert (await asyncio.wait_for(pool.run(SPEC, tmp_path / "f"), 60)).rows == 1
    finally:
        pool.stop()


async def test_a_child_that_dies_while_idle_does_not_break_later_builds(tmp_path):
    pool = RenderPool(target=targets.dispatch)
    pool.start()
    try:
        assert (await asyncio.wait_for(pool.run(SPEC, tmp_path / "a"), 60)).rows == 1
        executor = pool._executor
        for child in pool.processes():
            child.kill()
            child.join(5)
        await until(lambda: executor._broken)  # the executor has seen its child die
        try:
            outcome = await asyncio.wait_for(pool.run(SPEC, tmp_path / "b"), 90)
        except RenderCrashed:  # at worst the first build fails cleanly; the next one must work
            outcome = await asyncio.wait_for(pool.run(SPEC, tmp_path / "c"), 90)
        assert outcome.rows == 1
    finally:
        pool.stop()


async def test_a_pool_that_is_not_started_builds_nothing(tmp_path):
    with pytest.raises(PoolStopped):
        await RenderPool(target=targets.dispatch).run(SPEC, tmp_path / "f")


async def test_cancelling_the_caller_cancels_the_build_it_waits_for(tmp_path):
    import concurrent.futures

    class Held:  # an executor whose build never starts, so only the caller's cancel can end it
        def __init__(self):
            self.future = concurrent.futures.Future()

        def submit(self, *args):
            return self.future
    pool, held = RenderPool(target=targets.dispatch), Held()
    pool._executor = held
    task = asyncio.create_task(pool.run(SPEC, tmp_path / "f"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)  # the cancel reaches the concurrent future through a callback
    assert held.future.cancelled()
    pool._executor = None


# --- shared by downloads and scheduled emails (T10): one call at a time, each timed from its own start
async def test_a_queued_call_is_timed_from_its_own_start_not_from_when_it_queued(tmp_path):
    pool = RenderPool(target=targets.dispatch, timeout=6)
    pool.start()
    try:
        await asyncio.wait_for(pool.run(SPEC, tmp_path / "warm"), 60)  # the child's start-up is behind us
        first, second = (dataclasses.replace(SPEC, report_key="sleep:4") for _ in range(2))
        results = await asyncio.wait_for(asyncio.gather(pool.run(first, tmp_path / "a"),
                                                        pool.run(second, tmp_path / "b")), 60)
        assert results == [RenderOutcome(1, False)] * 2  # 4 s of waiting plus 4 s of building is not a timeout
    finally:
        pool.stop()


async def test_one_calls_timeout_never_kills_another_calls_build(tmp_path):
    pool = RenderPool(target=targets.dispatch, timeout=8)  # the child's start-up fits inside 8 s
    pool.start()
    try:
        slow = asyncio.create_task(pool.run(dataclasses.replace(SPEC, report_key="slow"), tmp_path / "slow"))
        await until(lambda: (tmp_path / "slow").exists())
        queued = asyncio.create_task(pool.run(SPEC, tmp_path / "queued"))  # waits for the slow one
        with pytest.raises(RenderTimeout):
            await asyncio.wait_for(slow, 30)
        assert await asyncio.wait_for(queued, 60) == RenderOutcome(1, False)  # built in the fresh child
    finally:
        pool.stop()
