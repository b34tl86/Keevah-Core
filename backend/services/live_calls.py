"""In-process registry of calls currently being handled, with fan-out to SSE subscribers.

State lives in the uvicorn worker's memory: run the backend with a single worker.
"""
import asyncio
import threading
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field

STALE_AFTER_SECONDS = 2 * 60 * 60
SUBSCRIBER_QUEUE_SIZE = 100


@dataclass(eq=False)
class Subscription:
    queue: asyncio.Queue
    loop: asyncio.AbstractEventLoop
    tenant_id: int | None  # None = every tenant (super-admin)
    departments: frozenset[str] | None = None  # None = every department
    seen: set[str] = field(default_factory=set)  # calls sent to a department-limited subscriber


def _offer(queue: asyncio.Queue, event: dict) -> None:
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        pass  # slow consumer: drop rather than grow without bound


class LiveCallRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: dict[str, dict] = {}
        self._touched: dict[str, float] = {}
        self._subs: set[Subscription] = set()

    def upsert(self, call_uuid: str, tenant_id: int, **fields) -> dict:
        updates = {k: v for k, v in fields.items() if v is not None}
        with self._lock:
            call = self._calls.setdefault(call_uuid, {"call_uuid": call_uuid, "tenant_id": tenant_id})
            before = call.get("status")
            call.update(updates)
            # How long a caller has waited on a transfer: from when the call reaches "transferring" until it leaves
            # it. The server keeps the time, so a dashboard opened mid-wait still shows the true wait.
            if call.get("status") != "transferring":
                call.pop("waiting_since", None)
            elif before != "transferring" or "waiting_since" not in call:
                call["waiting_since"] = datetime.now(timezone.utc).isoformat()
            self._touched[call_uuid] = time.monotonic()
            snapshot = dict(call)
        self._publish({"type": "call_update", "call": snapshot}, tenant_id)
        return snapshot

    def has(self, call_uuid: str) -> bool:
        with self._lock:
            return call_uuid in self._calls

    def claim(self, call_uuid: str, who: str) -> tuple[dict | None, str | None]:
        """One person at a time puts a call through from the dashboard: (the call, None) when `who` now holds it,
        (the call, the holder's name) when someone else already does, (None, None) when the call isn't live."""
        with self._lock:
            call = self._calls.get(call_uuid)
            if call is None:
                return None, None
            holder = call.get("taken_by")
            if holder:
                return dict(call), holder
            call["taken_by"] = who
            snapshot = dict(call)
            tenant_id = call["tenant_id"]
        self._publish({"type": "call_update", "call": snapshot}, tenant_id)
        return snapshot, None

    def release(self, call_uuid: str) -> None:
        """The put-through didn't happen (nobody answered, it failed): anyone may try again."""
        with self._lock:
            call = self._calls.get(call_uuid)
            if call is None or not call.pop("taken_by", None):
                return
            snapshot = dict(call)
            tenant_id = call["tenant_id"]
        self._publish({"type": "call_update", "call": snapshot}, tenant_id)

    def end(self, call_uuid: str) -> None:
        with self._lock:
            call = self._calls.pop(call_uuid, None)
            self._touched.pop(call_uuid, None)
        if call is not None:
            self._publish({"type": "call_ended", "call_uuid": call_uuid}, call["tenant_id"])

    def active(self, tenant_id: int | None, departments: frozenset[str] | None = None) -> list[dict]:
        """Calls in progress: one organisation's (every one's for None), and with departments only the calls being
        offered to one of them right now."""
        cutoff = time.monotonic() - STALE_AFTER_SECONDS
        with self._lock:
            for uuid in [u for u, t in self._touched.items() if t < cutoff]:
                self._calls.pop(uuid, None)
                self._touched.pop(uuid, None)
            calls = [dict(c) for c in self._calls.values()]
        return [c for c in calls if (tenant_id is None or c["tenant_id"] == tenant_id)
                and (departments is None or c.get("department") in departments)]

    def subscribe(self, tenant_id: int | None, departments: frozenset[str] | None = None) -> Subscription:
        sub = Subscription(asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE), asyncio.get_running_loop(), tenant_id,
                           departments)
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subs.discard(sub)

    def clear(self) -> None:
        with self._lock:
            self._calls.clear()
            self._touched.clear()

    @staticmethod
    def _for(sub: Subscription, event: dict) -> dict | None:
        """What a subscriber gets of an event: everything when it sees every department. A department-limited one
        gets a call's updates only while the call is with one of its departments, and call_ended for a call it was
        sent, when the call ends or moves to another department. Called under the lock."""
        if sub.departments is None:
            return event
        if event["type"] == "call_ended":
            if event["call_uuid"] in sub.seen:
                sub.seen.discard(event["call_uuid"])
                return event
            return None
        call = event["call"]
        if call.get("department") in sub.departments:
            sub.seen.add(call["call_uuid"])
            return event
        if call["call_uuid"] in sub.seen:
            sub.seen.discard(call["call_uuid"])
            return {"type": "call_ended", "call_uuid": call["call_uuid"]}
        return None

    def _publish(self, event: dict, tenant_id: int) -> None:
        with self._lock:
            targets = [(s, e) for s in self._subs if s.tenant_id is None or s.tenant_id == tenant_id
                       if (e := self._for(s, event)) is not None]
        for sub, sent in targets:
            # Endpoints may run in a worker thread; hand the event to the subscriber's loop.
            try:
                sub.loop.call_soon_threadsafe(_offer, sub.queue, sent)
            except RuntimeError:
                self.unsubscribe(sub)  # its event loop is gone


registry = LiveCallRegistry()
