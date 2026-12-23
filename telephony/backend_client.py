"""HTTP client for the backend's /internal API (loopback only, shared-secret authenticated)."""
import asyncio
import json
import logging

import httpx

log = logging.getLogger(__name__)
SEARCH_DEADLINE = 3.0  # seconds, for the whole lookup
CLAIM_DEADLINE = 3.0  # seconds: the person who answered a test call is waiting
RECORDING_INGEST_TIMEOUT = httpx.Timeout(connect=5.0, read=120.0, write=120.0, pool=5.0)  # a recording is tens of MB
APPOINTMENT_DEADLINE = 20.0  # seconds: a calendar check and an event, maybe a token refresh first
SCREEN_DEADLINE = 2.0  # seconds: every caller waits on it, so a slow answer lets the call through


def why_refused(resp: httpx.Response) -> str:
    """The backend's reason for refusing a request, for the log. Never the body itself: a validation error echoes
    what was sent, which may be a call's transcript."""
    try:
        detail = resp.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail[:200]
    if isinstance(detail, list):
        problems = [f"{'.'.join(str(p) for p in e.get('loc', []))}: {e.get('msg', '')}"
                    for e in detail[:5] if isinstance(e, dict)]
        return "; ".join(problems)[:300]
    return f"{len(resp.content)} bytes"


class BackendClient:
    def __init__(self, base_url: str, secret: str, *, http: httpx.AsyncClient | None = None,
                 retries: int = 4, backoff: float = 0.5) -> None:
        self._http = http or httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(5.0))
        self._headers = {"X-Internal-Secret": secret}
        self._retries = retries
        self._backoff = backoff

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get_config(self, tenant_id: int, caller: str | None = None) -> dict | None:
        """The organisation's settings for a call; with the caller ID, whether it's a returning caller too."""
        params = {"caller": caller[:200]} if caller else None
        try:
            resp = await self._http.get(f"/internal/config/{tenant_id}", headers=self._headers, params=params)
        except httpx.HTTPError:
            log.exception("Backend unreachable fetching config for tenant %s", tenant_id)
            return None
        if resp.status_code != 200:
            log.error("No telephony config for tenant %s (HTTP %s)", tenant_id, resp.status_code)
            return None
        return resp.json()

    async def confirm_shared_caller(self, tenant_id: int, caller_id: str | None, given_name: str) -> dict:
        """Verify a caller's spoken name on a shared/landline number (#80)."""
        try:
            resp = await self._http.post(
                "/internal/caller-context",
                json={"tenant_id": tenant_id, "caller_id": caller_id, "given_name": given_name[:80]},
                headers=self._headers,
                timeout=2.0,
            )
            if resp.status_code == 200:
                return resp.json()
        except httpx.HTTPError:
            log.warning("Shared caller context lookup failed for tenant %s", tenant_id)
        return {"matched": False}

    async def post_live(self, update: dict) -> None:
        """Dashboard live-state update. Best effort: never let it disturb the call."""
        try:
            resp = await self._http.post("/internal/calls/live", json=update, headers=self._headers, timeout=2.0)
            if resp.status_code >= 400:
                log.warning("Live update rejected (HTTP %s): %s", resp.status_code, why_refused(resp))
        except httpx.HTTPError:
            log.warning("Live update not delivered", exc_info=True)

    async def claim_test_call(self, token: str, tenant_id: int, call_uuid: str) -> dict | None:
        """Claim a test call's one-off token for the call just registered: {"ok": bool, "reason": str | None}.
        None when the backend couldn't be asked or gave no usable answer: register() then asks once more, and if
        that fails too it hangs the call up, since an unconfirmed test call must never reach a receptionist (its
        route might be another organisation's). The token is never logged."""
        try:
            resp = await self._http.post("/internal/test-calls/claim", headers=self._headers, timeout=CLAIM_DEADLINE,
                                         json={"token": token, "tenant_id": tenant_id, "call_uuid": call_uuid})
        except httpx.HTTPError as exc:
            log.warning("Backend unreachable claiming a test call for tenant %s (%s)", tenant_id, type(exc).__name__)
            return None
        if resp.status_code != 200:
            log.error("Test call claim rejected (HTTP %s)", resp.status_code)
            return None
        try:
            answer = resp.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
            log.error("Test call claim gave an answer that isn't one")
            return None
        return answer

    async def finish_test_call(self, tenant_id: int, call_uuid: str) -> bool:
        """A waiting audio test call has played to the end (or the person hung up): its test is finished. Such a call
        makes no call record, so this is what moves its test on. Best effort: the backend's clean-up closes it
        otherwise."""
        try:
            resp = await self._http.post("/internal/test-calls/finished", headers=self._headers, timeout=CLAIM_DEADLINE,
                                         json={"tenant_id": tenant_id, "call_uuid": call_uuid})
        except httpx.HTTPError as exc:
            log.warning("Backend unreachable finishing a test call for tenant %s (%s)", tenant_id, type(exc).__name__)
            return False
        return resp.status_code < 300

    async def search_knowledge(self, tenant_id: int, question: str) -> list[dict] | None:
        """Passages from the organisation's knowledge base. None = the lookup itself failed (an outage is not a
        gap in the knowledge base); [] = it worked and found nothing."""
        try:
            async with asyncio.timeout(SEARCH_DEADLINE):
                resp = await self._http.get(f"/internal/knowledge/{tenant_id}/search", params={"q": question},
                                            headers=self._headers, timeout=SEARCH_DEADLINE)
            if resp.status_code != 200:
                log.warning("Knowledge search rejected (HTTP %s)", resp.status_code)
                return None
            return list(resp.json().get("passages") or [])
        except (httpx.HTTPError, ValueError, AttributeError, TimeoutError):
            log.warning("Knowledge search failed", exc_info=True)
            return None

    async def ingest(self, tenant_id: int, payload: dict) -> bool:
        recorded = bool(payload.get("recording"))
        if recorded:
            # Tens of MB of base64: turned into JSON once, in a worker thread, so the calls sharing the event loop
            # never wait on it.
            body = await asyncio.to_thread(lambda: json.dumps(payload).encode("utf-8"))
            send = {"content": body, "headers": {**self._headers, "Content-Type": "application/json"},
                    "timeout": RECORDING_INGEST_TIMEOUT}
        else:
            send = {"json": payload, "headers": self._headers}
        for attempt in range(1, self._retries + 1):
            try:
                resp = await self._http.post("/internal/calls/ingest", params={"tenant_id": tenant_id}, **send)
            except httpx.HTTPError:
                log.warning("Ingest attempt %d/%d failed", attempt, self._retries, exc_info=True)
            else:
                if resp.status_code < 300:
                    return True
                if resp.status_code < 500:
                    log.error("Ingest rejected (HTTP %s): %s", resp.status_code, why_refused(resp))
                    return False
                log.warning("Ingest attempt %d/%d got HTTP %s", attempt, self._retries, resp.status_code)
            if attempt < self._retries:
                await asyncio.sleep(self._backoff * 2 ** (attempt - 1))
        return False

    async def screen_call(self, tenant_id: int, call_uuid: str, caller_id: str, caller_name: str) -> dict | None:
        """Is this new call's caller blocked (issue #35)? {"blocked": bool, "action", "message_key",
        "fallback_extension"}. None when the backend can't say in time: the call goes ahead, as it would without
        blocking (a backend that can't answer this can't give the call its settings either)."""
        try:
            resp = await self._http.post("/internal/calls/screen", headers=self._headers, timeout=SCREEN_DEADLINE,
                                         json={"tenant_id": tenant_id, "call_uuid": call_uuid,
                                               "caller_id": caller_id[:256], "caller_name": caller_name[:256]})
        except httpx.HTTPError as exc:
            log.warning("Couldn't screen a call for tenant %s (%s); letting it through", tenant_id, type(exc).__name__)
            return None
        if resp.status_code != 200:
            log.warning("Call screening refused (HTTP %s); letting the call through", resp.status_code)
            return None
        try:
            answer = resp.json()
        except ValueError:
            return None
        return answer if isinstance(answer, dict) and isinstance(answer.get("blocked"), bool) else None

    async def dial_out(self, request: dict) -> dict | None:
        """Ask the backend to check a staff member's PIN and, if it's right, save the number and say what to dial.
        None when it can't be reached or answers oddly: nothing is dialled then. The request holds the PIN keyed in,
        so neither it nor the response is ever logged."""
        try:
            resp = await self._http.post("/internal/dial-out", json=request, headers=self._headers, timeout=10.0)
        except httpx.HTTPError:
            log.warning("Dial-out check failed: the backend couldn't be reached")
            return None
        if resp.status_code != 200:
            log.warning("Dial-out check rejected (HTTP %s)", resp.status_code)
            return None
        try:
            answer = resp.json()
        except ValueError:
            return None
        return answer if isinstance(answer, dict) else None

    async def appointments(self, tenant_id: int, action: str, body: dict) -> dict | None:
        """Booking tools (issue #39): action is slots, book, reschedule or cancel. The backend's answer, always a dict
        with "ok"; None when it couldn't be reached. Tried twice on a network failure: the backend makes each booking
        once however often it's asked (keyed by call, type and start)."""
        for attempt in (1, 2):
            try:
                resp = await self._http.post(f"/internal/appointments/{tenant_id}/{action}", json=body,
                                             headers=self._headers, timeout=APPOINTMENT_DEADLINE)
            except httpx.HTTPError as exc:
                log.warning("Booking %s attempt %d failed (%s)", action, attempt, type(exc).__name__)
                continue
            if resp.status_code != 200:
                log.warning("Booking %s rejected (HTTP %s): %s", action, resp.status_code, why_refused(resp))
                return None
            try:
                answer = resp.json()
            except ValueError:
                return None
            return answer if isinstance(answer, dict) and isinstance(answer.get("ok"), bool) else None
        return None
