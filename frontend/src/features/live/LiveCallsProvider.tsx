// One live-calls stream for the whole app: the dashboard and the phone strip read the same connection.
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
import { callLogKeys } from "@/features/call-logs/api";
import { dashboardKeys } from "@/features/dashboard/api";
import { liveContextQuery } from "@/features/reception/api";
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
  const queryClient = useQueryClient();
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach(clearTimeout);
  }, []);
  const onCallEnded = useCallback(
    (uuid: string) => {
      // On every page: the numbers, the call logs, Messages and its badge all follow a call ending.
      const refresh = () => {
        void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
        void queryClient.invalidateQueries({ queryKey: callLogKeys.all });
      };
      refresh();
      // The call record (and so the numbers) is posted after the summary is written, a few seconds after hang-up.
      const timer = setTimeout(() => {
        timers.current.delete(timer);
        refresh();
      }, 5_000);
      timers.current.add(timer);
      listeners.current.forEach((fn) => fn(uuid));
    },
    [queryClient],
  );
  const live = useLiveCalls({ onCallEnded, organisation });
  // An operator's stream carries every organisation's calls; with one active, only that one's are shown.
  const scoped = useMemo(
    () =>
      isSuper && organisation !== null
        ? live.calls.filter((c) => c.tenant_id === organisation)
        : live.calls,
    [isSuper, organisation, live.calls],
  );
  // The saved contact's company, beside the name, where the organisation is known (the Reception view shares this query).
  const context = useQuery({
    ...liveContextQuery(organisation ?? undefined),
    enabled: organisation !== null && scoped.length > 0,
  });
  const calls = useMemo(
    () =>
      scoped.map((c) => {
        const company = context.data?.[c.call_uuid]?.contact_company;
        return company ? { ...c, contact_company: company } : c;
      }),
    [scoped, context.data],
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
