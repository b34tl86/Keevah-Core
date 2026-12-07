import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/errors";
import { setDisplayTimeZone } from "@/lib/format";
import { applyBranding } from "@/theme/branding";
import { onScopeChanged, onSessionExpired, sessionFlag } from "@/lib/session";
import { getActiveOrgId, setActiveOrgId } from "./active-org";
import type { Me } from "@/types/api";

export const ME_KEY = ["me"] as const;

type AuthStatus = "loading" | "authenticated" | "anonymous" | "error";

interface AuthContextValue {
  user: Me | null;
  status: AuthStatus;
  error: unknown;
  retry: () => void;
  /** Store the signed-in user after a successful POST /auth/login. */
  signedIn: (me: Me) => void;
  /** End this device's session. Always clears local state, even if the request fails. */
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function fetchMe(): Promise<Me | null> {
  try {
    return await api.get<Me>("/auth/me");
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return null;
    throw err;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  // What a person may do can change while they're signed in, so me is refreshed now and then (and on a 403).
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, gcTime: Infinity, refetchOnWindowFocus: true });
  // Set during render, not in an effect, so the first page already shows the organisation's times and its first
  // requests already name the organisation the server chose.
  setDisplayTimeZone(me.data?.time_zone);
  // Each answer is followed once, when it arrives, so a switch in progress (the store already names the new
  // organisation, its answer not back yet) isn't undone by a render of the old answer.
  const [followed, setFollowed] = useState<Me | null | undefined>(undefined);
  if (me.data !== followed) {
    setFollowed(me.data);
    followServer(me.data);
    // Before the shell renders; a signed-out answer (null) clears it. An operator's is the organisation in view,
    // applied by the shell (use-branding.ts).
    if (me.data !== undefined && !me.data?.is_super_admin) applyBranding(me.data?.active?.branding ?? null, me.data?.active?.tenant_id ?? null);
  }

  const clearSession = useCallback(() => {
    queryClient.setQueryData(ME_KEY, null);
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
  }, [queryClient]);

  // A refresh failed somewhere (API call or SSE): drop the user; RequireAuth sends them to /login.
  useEffect(() => onSessionExpired(clearSession), [clearSession]);
  // A 403, or an organisation they can no longer use: ask the server again what they may do.
  useEffect(() => onScopeChanged(() => void queryClient.invalidateQueries({ queryKey: ME_KEY })), [queryClient]);

  const value = useMemo<AuthContextValue>(() => {
    const status: AuthStatus = me.isPending ? "loading" : me.isError ? "error" : me.data ? "authenticated" : "anonymous";
    return {
      user: me.data ?? null,
      status,
      error: me.error,
      retry: () => void me.refetch(),
      signedIn: (user) => {
        sessionFlag.set(true);
        queryClient.setQueryData(ME_KEY, user);
      },
      signOut: async () => {
        try {
          await api.post("/auth/logout");
        } catch {
          /* the cookies expire on their own; sign out locally regardless */
        }
        sessionFlag.set(false);
        setActiveOrgId(null);
        clearSession();
      },
    };
  }, [me, queryClient, clearSession]);

  return <AuthContext value={value}>{children}</AuthContext>;
}

/** The tab's organisation follows the one the server answered for. Operators never keep one. */
function followServer(me: Me | null | undefined) {
  if (!me) return;
  const stored = getActiveOrgId();
  const wanted = me.is_super_admin ? null : (me.active?.tenant_id ?? null);
  if (stored !== wanted && (wanted !== null || me.is_super_admin)) setActiveOrgId(wanted);
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

/** The signed-in user. Only call below <RequireAuth>. */
export function useUser(): Me {
  const { user } = useAuth();
  if (!user) throw new Error("useUser called outside <RequireAuth>");
  return user;
}

export { fetchMe };
