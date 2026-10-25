// fetch() wrapper used by every request: JSON in and out, CSRF header on writes, a timeout,
// typed errors, and one transparent refresh-and-retry when the access token has expired.
import { ApiError, NetworkError, TimeoutError, apiErrorFrom } from "./errors";
import { csrfHeader, refreshSession, sessionExpired } from "./session";

export type QueryValue = string | number | boolean | null | undefined;
export type Query = Record<string, QueryValue>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  query?: Query;
  signal?: AbortSignal;
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 15_000;
// These answer 401 for a wrong password, a wrong code or a dead session; retrying them makes no sense.
const NO_REFRESH = new Set([
  "/auth/login",
  "/auth/login/verify",
  "/auth/login/enrol/start",
  "/auth/login/enrol/confirm",
  "/auth/password-reset/request",
  "/auth/password-reset/confirm",
  "/auth/refresh",
  "/auth/logout",
]);

/** Builds "?a=1&b=x", dropping empty values so URLs stay clean. */
export function toQueryString(query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function withTimeout(signal: AbortSignal | undefined, ms: number): { signal: AbortSignal; timedOut: () => boolean } {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, ms);
  const forward = () => controller.abort(signal?.reason);
  if (signal?.aborted) forward();
  else signal?.addEventListener("abort", forward, { once: true });
  controller.signal.addEventListener("abort", () => clearTimeout(timer), { once: true });
  return { signal: controller.signal, timedOut: () => timedOut };
}

async function send(path: string, opts: RequestOptions): Promise<Response> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: string | undefined;
  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  // Read the CSRF cookie at send time: login and refresh rotate it.
  if (method !== "GET") Object.assign(headers, csrfHeader());

  const { signal, timedOut } = withTimeout(opts.signal, opts.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  try {
    return await fetch(path + toQueryString(opts.query), { method, headers, body, signal, credentials: "same-origin" });
  } catch (err) {
    if (timedOut()) throw new TimeoutError();
    if (opts.signal?.aborted) throw err; // caller cancelled (e.g. React Query): let it propagate as-is
    throw new NetworkError();
  }
}

export async function request<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  let resp = await send(path, opts);
  if (resp.status === 401 && !NO_REFRESH.has(path)) {
    if (await refreshSession()) resp = await send(path, opts);
    if (resp.status === 401) {
      sessionExpired();
      throw await apiErrorFrom(resp);
    }
  }
  if (!resp.ok) throw await apiErrorFrom(resp);
  if (resp.status === 204) return undefined as T;
  const text = await resp.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>(path, { query, signal }),
  post: <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body }),
  put: <T>(path: string, body?: unknown) => request<T>(path, { method: "PUT", body }),
  delete: <T = void>(path: string) => request<T>(path, { method: "DELETE" }),
};

export { ApiError };
