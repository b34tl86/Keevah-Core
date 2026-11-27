"""The render pool: one spawned child process that builds download files, so a heavy or stuck build cannot stall the
web server. Stop ends the child; so does a build that runs past the time limit.

Downloads and scheduled report emails share it (T10): one lock lets their calls in strictly one at a time, and a
call's time limit starts only once it holds the lock, so waiting in line never counts and one call's time limit never
ends another's build."""
import asyncio
import multiprocessing
import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import timedelta
from pathlib import Path

from backend.services.reports.render import RenderOutcome, RenderSpec, render_to_file

RENDER_TIMEOUT = timedelta(minutes=30)
_JOIN_SECONDS = 2


class RenderTimeout(Exception):
    """A build ran past the time limit and its child was ended."""


class RenderCrashed(Exception):
    """The child died while building (killed, out of memory, a hard crash)."""


class PoolStopped(Exception):
    """The pool is not running, or was stopped while a build was in flight."""


def _child_started() -> None:
    """Runs once in the child: same log rules as the server, and a lower CPU priority so live calls win."""
    from backend import log_safety
    from backend.config import settings

    log_safety.configure(settings)
    if hasattr(os, "nice"):  # not on Windows
        os.nice(10)


class RenderPool:
    def __init__(self, target: Callable[[RenderSpec, Path], RenderOutcome] = render_to_file, *,
                 timeout: float = RENDER_TIMEOUT.total_seconds()):
        self._target = target
        self._timeout = timeout
        self._executor: ProcessPoolExecutor | None = None
        self._lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None

    @property
    def started(self) -> bool:
        return self._executor is not None

    def start(self) -> None:
        if self._executor is None:
            self._executor = ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=_child_started)

    @staticmethod
    def _children(executor: ProcessPoolExecutor) -> list[multiprocessing.Process]:
        # Python 3.12 has no ProcessPoolExecutor.terminate_workers(), so read the private map.
        return list((getattr(executor, "_processes", None) or {}).values())

    def processes(self) -> list[multiprocessing.Process]:
        return [] if self._executor is None else self._children(self._executor)

    def stop(self) -> None:
        executor, self._executor = self._executor, None
        if executor is None:
            return
        children = self._children(executor)
        for child in children:
            child.terminate()
        for child in children:
            child.join(_JOIN_SECONDS)
            if child.is_alive():
                child.kill()
                child.join(_JOIN_SECONDS)
        executor.shutdown(wait=False, cancel_futures=True)

    def _restart_if_current(self, executor: ProcessPoolExecutor) -> None:
        """Replace a pool that timed out or broke, but never one that stop() has already ended."""
        if self._executor is executor:
            self.stop()
            self.start()

    def _lock_here(self) -> asyncio.Lock:
        """The lock, made for the running loop: an asyncio lock belongs to one loop (each test has its own).

        Only ONE event loop may use the pool at a time. Calls from two loops at once would each get their own lock,
        so they would no longer be one at a time. The app has one loop: the server's."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock, self._lock_loop = asyncio.Lock(), loop
        return self._lock

    async def run(self, spec: RenderSpec, out_path: Path) -> RenderOutcome:
        async with self._lock_here():  # first come, first served: one letting go and asking again goes behind
            return await self._run_alone(spec, out_path)

    async def _run_alone(self, spec: RenderSpec, out_path: Path) -> RenderOutcome:
        executor = self._executor  # read once the lock is held: the call before may have restarted or stopped it
        if executor is None:
            raise PoolStopped("the render pool is not running")
        try:
            try:
                submitted = executor.submit(self._target, spec, out_path)
            except BrokenProcessPool:  # the child died while idle: none of this build ran, so start afresh, once
                self._restart_if_current(executor)
                if self._executor is None:
                    raise PoolStopped("the render pool is not running") from None
                executor = self._executor
                submitted = executor.submit(self._target, spec, out_path)
            future = asyncio.wrap_future(submitted)
            # asyncio.wait, not wait_for: a TimeoutError raised by the build itself must reach the caller as is.
            try:
                done, _ = await asyncio.wait({future}, timeout=self._timeout)
            except asyncio.CancelledError:  # the caller was cancelled (shutdown): a build not yet begun never begins
                future.cancel()
                raise
            if not done:
                future.cancel()
                self._restart_if_current(executor)
                raise RenderTimeout(f"the build ran past {self._timeout:g} seconds")
            return future.result()
        except BrokenProcessPool as err:
            if self._executor is not executor:  # stop() ended it, on purpose
                raise PoolStopped("the render pool was stopped") from err
            self._restart_if_current(executor)
            raise RenderCrashed("the build's process ended unexpectedly") from err


render_pool = RenderPool()
