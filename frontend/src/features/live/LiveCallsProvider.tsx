// One live-calls stream for the whole app: the dashboard and the phone strip read the same connection.
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from "react";
import { useAuth } from "@/auth/auth";
import {
  useLiveCalls,
  type LiveState,
} from "@/features/dashboard/use-live-calls";
import { can } from "@/lib/capabilities";
import type { LiveCall } from "@/types/api";

interface LiveCallsValue {
  /** False without dashboard.view: no stream is opened. */
  enabled: boolean;
  status: LiveState;
  calls: LiveCall[];
}

type EndedListener = (uuid: string) => void;

interface Ctx extends LiveCallsValue {
  listeners: { current: Set<EndedListener> };
}

const OFF: Ctx = {
  enabled: false,
  status: "connecting",
  calls: [],
  listeners: { current: new Set() },
};
const LiveCallsContext = createContext<Ctx | null>(null);

/** Only mounted when the person may see the stream, so the hook is never called conditionally. */
function Stream({
  organisation,
  isSuper,
  children,
}: {
  organisation: number | null;
  isSuper: boolean;
  children: ReactNode;
}) {
  const listeners = useRef(new Set<EndedListener>());
  const onCallEnded = useCallback(
    (uuid: string) => listeners.current.forEach((fn) => fn(uuid)),
    [],
  );
  const live = useLiveCalls({ onCallEnded, organisation });
  // An operator's stream carries every organisation's calls; with one active, only that one's are shown.
  const calls = useMemo(
    () =>
      isSuper && organisation !== null
        ? live.calls.filter((c) => c.tenant_id === organisation)
        : live.calls,
    [isSuper, organisation, live.calls],
  );
  const value = useMemo<Ctx>(
    () => ({ enabled: true, status: live.status, calls, listeners }),
    [live.status, calls],
  );
  return <LiveCallsContext value={value}>{children}</LiveCallsContext>;
}

export function LiveCallsProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user || !can(user, "dashboard.view")) {
    return <LiveCallsContext value={OFF}>{children}</LiveCallsContext>;
  }
  return (
    <Stream
      organisation={user.active?.tenant_id ?? null}
      isSuper={user.is_super_admin}
    >
      {children}
    </Stream>
  );
}

export function useLiveCallsContext(): LiveCallsValue {
  const ctx = useContext(LiveCallsContext);
  if (!ctx)
    throw new Error(
      "useLiveCallsContext must be used inside <LiveCallsProvider>",
    );
  return ctx;
}

/** Calls `listener` whenever a call ends, for as long as the component is mounted. */
export function useOnCallEnded(listener: EndedListener): void {
  const ctx = useContext(LiveCallsContext);
  const ref = useRef(listener);
  useEffect(() => {
    ref.current = listener;
  }, [listener]);
  const set = ctx?.listeners.current;
  useEffect(() => {
    if (!set) return;
    const fn: EndedListener = (uuid) => ref.current(uuid);
    set.add(fn);
    return () => void set.delete(fn);
  }, [set]);
}
