// fetch() wrapper used by every request: JSON in and out (or a multipart upload), CSRF header on writes, a
// timeout, typed errors, and one transparent refresh-and-retry when the access token has expired.
import { ApiError, NetworkError, TimeoutError, apiErrorFrom } from "./errors";
import { getActiveOrgId } from "@/auth/active-org";
import { csrfHeader, refreshSession, scopeChanged, sessionExpired } from "./session";

export type QueryValue = string | number | boolean | null | undefined;
export type Query = Record<string, QueryValue>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON, except FormData, which goes as multipart with the browser's own boundary. */
  body?: unknown;
  query?: Query;
  signal?: AbortSignal;
  timeoutMs?: number;
  /** "bytes" for a response that isn't JSON, such as a recording; "file" for a download, with its name. */
  responseType?: "json" | "bytes" | "file";
}

/** The API's 404 for an organisation the person can't use (backend/services/scope.py ORG_NOT_FOUND). */
const ORG_NOT_FOUND = "Organisation not found";
const DEFAULT_TIMEOUT_MS = 15_000;
// A 20 MB document on a slow office line takes longer than a JSON request.
const UPLOAD_TIMEOUT_MS = 120_000;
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

/**
 * The file name in a Content-Disposition header: filename* (RFC 5987, decoded) before filename, without any path,
 * so a name can't point outside the downloads folder. Null when there is none.
 */
export function fileNameFrom(disposition: string | null): string | null {
  if (!disposition) return null;
  let name: string | null = null;
  const extended = /filename\*\s*=\s*[^']*'[^']*'([^;]+)/i.exec(disposition);
  if (extended) {
    try {
      name = decodeURIComponent(extended[1]!.trim());
    } catch {
      name = null; // a malformed escape: fall back to the plain filename
    }
  }
  if (name === null) {
    const plain = /filename\s*=\s*(?:"([^"]*)"|([^;\s]+))/i.exec(disposition);
    name = plain ? (plain[1] ?? plain[2] ?? null) : null;
  }
  const base = name?.split(/[/\\]/).pop()?.trim();
  return base || null;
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

/** Every /api and /auth request names the organisation this tab is using, unless it names one itself. */
function withOrganisation(path: string, query: Query | undefined): Query | undefined {
  if (!path.startsWith("/api/") && !path.startsWith("/auth/")) return query;
  const named = query?.tenant_id;
  if ((named !== undefined && named !== null && named !== "") || /[?&]tenant_id=/.test(path)) return query;
  const id = getActiveOrgId();
  return id === null ? query : { ...query, tenant_id: id };
}

async function send(path: string, opts: RequestOptions): Promise<Response> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: BodyInit | undefined;
  if (opts.body instanceof FormData) {
    body = opts.body; // no Content-Type: fetch sets multipart/form-data with the boundary
  } else if (opts.body instanceof Blob) {
    headers["Content-Type"] = "application/octet-stream"; // raw bytes (a chunk of an upload)
    body = opts.body;
  } else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  // Read the CSRF cookie at send time: login and refresh rotate it.
  if (method !== "GET") Object.assign(headers, csrfHeader());

  const { signal, timedOut } = withTimeout(opts.signal, opts.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  try {
    return await fetch(path + toQueryString(withOrganisation(path, opts.query)), { method, headers, body, signal, credentials: "same-origin" });
  } catch (err) {
    if (timedOut()) throw new TimeoutError();
    if (opts.signal?.aborted) throw err; // caller cancelled (e.g. React Query): let it propagate as-is
    throw new NetworkError();
  }
}

/** A file answer: its bytes, the server's name for it (if any) and the HTTP status (202 when it is a job, not a file). */
export interface FileResult {
  blob: Blob;
  fileName: string | null;
  status: number;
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
  if (!resp.ok) {
    const error = await apiErrorFrom(resp);
    // Only the organisation's own routes: /auth answers 403 for a wrong code or a sign-in rule.
    if (path.startsWith("/api/") && (resp.status === 403 || (resp.status === 404 && error.message === ORG_NOT_FOUND))) scopeChanged();
    throw error;
  }
  if (resp.status === 204) return undefined as T;
  if (opts.responseType === "bytes") return (await resp.arrayBuffer()) as T;
  if (opts.responseType === "file") {
    return { blob: await resp.blob(), fileName: fileNameFrom(resp.headers.get("Content-Disposition")), status: resp.status } as T;
  }
  const text = await resp.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>(path, { query, signal }),
  post: <T>(path: string, body?: unknown, query?: Query) => request<T>(path, { method: "POST", body, query }),
  put: <T>(path: string, body?: unknown, query?: Query) => request<T>(path, { method: "PUT", body, query }),
  delete: <T = void>(path: string, query?: Query) => request<T>(path, { method: "DELETE", query }),
  patch: <T>(path: string, body?: unknown, query?: Query) => request<T>(path, { method: "PATCH", body, query }),
  /** POSTs JSON and returns the response's bytes (a recording). Same CSRF header, refresh-and-retry and errors. */
  postForBytes: (path: string, body?: unknown, timeoutMs?: number) =>
    request<ArrayBuffer>(path, { method: "POST", body, timeoutMs, responseType: "bytes" }),
  /** POSTs JSON and returns the file it answers with and its name, if the server gave one (a report download). */
  postForFile: (path: string, body?: unknown, opts: { query?: Query; timeoutMs?: number } = {}) =>
    request<FileResult>(path, { method: "POST", body, ...opts, responseType: "file" }),
  /** GETs a file: the same shape. */
  getFile: (path: string, opts: { query?: Query; timeoutMs?: number } = {}) =>
    request<FileResult>(path, { ...opts, responseType: "file" }),
  /** POSTs one file as multipart/form-data under `field`. Same CSRF header, refresh-and-retry and errors. */
  upload: <T>(path: string, file: File, field = "file", query?: Query) => {
    const form = new FormData();
    form.append(field, file);
    return request<T>(path, { method: "POST", body: form, query, timeoutMs: UPLOAD_TIMEOUT_MS });
  },
};

export { ApiError };
