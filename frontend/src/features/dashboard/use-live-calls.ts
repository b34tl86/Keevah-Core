// Live calls over SSE (/api/events/calls): snapshot, then call_update / call_ended deltas.
import { useEffect, useReducer, useRef } from "react";
import { parseUtc } from "@/lib/format";
import { getActiveOrgId, withActiveOrg } from "@/auth/active-org";
import { refreshSession, scopeChanged } from "@/lib/session";
import type { LiveCall } from "@/types/api";

export type LiveState = "connecting" | "live" | "reconnecting";

type Action =
  | { type: "snapshot"; calls: LiveCall[] }
  | { type: "update"; call: LiveCall }
  | { type: "ended"; uuid: string }
  | { type: "status"; status: LiveState };

interface State {
  status: LiveState;
  calls: Map<string, LiveCall>;
}

export function liveCallsReducer(state: State, action: Action): State {
  switch (action.type) {
    case "snapshot":
      return { status: "live", calls: new Map(action.calls.map((c) => [c.call_uuid, c])) };
    case "update": {
      const calls = new Map(state.calls);
      calls.set(action.call.call_uuid, { ...calls.get(action.call.call_uuid), ...action.call });
      return { ...state, calls };
    }
    case "ended": {
      if (!state.calls.has(action.uuid)) return state;
      const calls = new Map(state.calls);
      calls.delete(action.uuid);
      return { ...state, calls };
    }
    case "status":
      return state.status === action.status ? state : { ...state, status: action.status };
  }
}

function parse<T>(data: string): T | null {
  try {
    return JSON.parse(data) as T;
  } catch {
    return null; // a malformed event is dropped, never thrown into React
  }
}

export const RETRY_MIN_MS = 2_000;
export const RETRY_MAX_MS = 30_000;

/**
 * `organisation`: the organisation the tab is using (me.active.tenant_id); the stream reconnects when it changes, so
 * it always names the one on screen. Operators pass nothing and see every organisation.
 */
export function useLiveCalls({
  onCallEnded,
  organisation = null,
}: { onCallEnded?: (uuid: string) => void; organisation?: number | null } = {}) {
  const [state, dispatch] = useReducer(liveCallsReducer, { status: "connecting", calls: new Map() });
  const endedRef = useRef(onCallEnded);
  useEffect(() => {
    endedRef.current = onCallEnded;
  }, [onCallEnded]);

  useEffect(() => {
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = RETRY_MIN_MS;
    let cancelled = false;

    const connect = () => {
      source = new EventSource(withActiveOrg("/api/events/calls"));
      source.addEventListener("open", () => {
        delay = RETRY_MIN_MS;
      });
      source.addEventListener("snapshot", (e) => {
        const body = parse<{ calls: LiveCall[] }>((e as MessageEvent<string>).data);
        if (body) dispatch({ type: "snapshot", calls: body.calls ?? [] });
      });
      source.addEventListener("call_update", (e) => {
        const body = parse<{ call: LiveCall }>((e as MessageEvent<string>).data);
        if (body?.call?.call_uuid) dispatch({ type: "update", call: body.call });
      });
      source.addEventListener("call_ended", (e) => {
        const body = parse<{ call_uuid: string }>((e as MessageEvent<string>).data);
        if (!body?.call_uuid) return;
        dispatch({ type: "ended", uuid: body.call_uuid });
        endedRef.current?.(body.call_uuid);
      });
      source.addEventListener("error", () => {
        // EventSource can't see the 401 behind an expired session, so refresh before reconnecting.
        // If the session is really gone, the next API call (metrics poll, ≤30 s) signs the user out.
        source?.close();
        dispatch({ type: "status", status: "reconnecting" });
        // The stream also ends when what they may see changes (a role, departments, switched off): ask me again.
        if (getActiveOrgId() !== null) scopeChanged();
        // Refresh in the timer, not here: the browser also fires "error" as the page unloads (a reload, a link out),
        // and a refresh sent then is cut off after the server has rotated the token, so the browser keeps the old
        // one and is signed out once the 30 s grace has passed. A page that has gone runs no timers.
        timer = setTimeout(() => {
          void refreshSession().finally(() => {
            if (!cancelled) connect();
          });
        }, delay);
        delay = Math.min(delay * 2, RETRY_MAX_MS);
      });
    };

    connect();
    return () => {
      cancelled = true;
      clearTimeout(timer);
      source?.close();
    };
  }, [organisation]);

  return { status: state.status, calls: byStartTime(state.calls) };
}

/** Oldest call first; calls whose start time hasn't arrived yet go last. */
function byStartTime(calls: Map<string, LiveCall>): LiveCall[] {
  const time = (c: LiveCall) => parseUtc(c.started_at)?.getTime() ?? Number.POSITIVE_INFINITY;
  return [...calls.values()].sort((a, b) => time(a) - time(b));
}
