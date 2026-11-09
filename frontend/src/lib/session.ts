// Session plumbing shared by the API client, the SSE hook and the auth provider.

const SESSION_FLAG = "ng:session";

/**
 * Advisory "this browser has signed in" flag. The refresh cookie is HttpOnly and invisible to
 * JS; this only decides whether a silent refresh is worth attempting, so anonymous visits don't
 * spend the /auth/refresh rate limit (10/min per IP).
 */
export const sessionFlag = {
  get(): boolean {
    try {
      return window.localStorage.getItem(SESSION_FLAG) === "1";
    } catch {
      return true; // storage blocked: just try the refresh
    }
  },
  set(on: boolean): void {
    try {
      if (on) window.localStorage.setItem(SESSION_FLAG, "1");
      else window.localStorage.removeItem(SESSION_FLAG);
    } catch {
      /* storage blocked */
    }
  },
};

export function getCookie(name: string): string {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : "";
}

export const csrfHeader = (): Record<string, string> => ({ "X-CSRF-Token": getCookie("csrf_token") });

let refreshing: Promise<boolean> | null = null;
let lastRefreshAt = 0;

/**
 * Rotate the session. Single-flight: the SSE reconnect, a 401 retry and the keep-alive timer
 * often fire together (e.g. after a laptop wakes) and share one request.
 */
export function refreshSession(): Promise<boolean> {
  if (!sessionFlag.get()) return Promise.resolve(false);
  refreshing ??= fetch("/auth/refresh", {
    method: "POST",
    credentials: "same-origin",
    headers: { Accept: "application/json", ...csrfHeader() },
  })
    .then((resp) => {
      if (resp.ok) lastRefreshAt = Date.now();
      return resp.ok;
    })
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export const msSinceLastRefresh = () => Date.now() - lastRefreshAt;

type Listener = () => void;
const expiredListeners = new Set<Listener>();

/** Called when a refresh fails: the AuthProvider clears state and the guards redirect to /login. */
export function onSessionExpired(listener: Listener): () => void {
  expiredListeners.add(listener);
  return () => expiredListeners.delete(listener);
}

export function sessionExpired(): void {
  sessionFlag.set(false);
  for (const listener of expiredListeners) listener();
}

const scopeListeners = new Set<Listener>();

/** What the person may do may have changed (a 403, an organisation they can no longer use, a live stream that
 * won't reconnect): the AuthProvider refreshes /auth/me. */
export function onScopeChanged(listener: Listener): () => void {
  scopeListeners.add(listener);
  return () => scopeListeners.delete(listener);
}

export function scopeChanged(): void {
  for (const listener of scopeListeners) listener();
}
