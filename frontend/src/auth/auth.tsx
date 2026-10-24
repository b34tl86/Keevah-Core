import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/errors";
import { setDisplayTimeZone } from "@/lib/format";
import { onSessionExpired, sessionFlag } from "@/lib/session";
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
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: Infinity, gcTime: Infinity });
  // Set during render, not in an effect, so the first page already shows the organisation's times.
  setDisplayTimeZone(me.data?.time_zone);

  const clearSession = useCallback(() => {
    queryClient.setQueryData(ME_KEY, null);
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
  }, [queryClient]);

  // A refresh failed somewhere (API call or SSE): drop the user; RequireAuth sends them to /login.
  useEffect(() => onSessionExpired(clearSession), [clearSession]);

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
        clearSession();
      },
    };
  }, [me, queryClient, clearSession]);

  return <AuthContext value={value}>{children}</AuthContext>;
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
