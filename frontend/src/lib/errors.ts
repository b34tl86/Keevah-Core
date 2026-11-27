// Error types thrown by lib/api.ts, and helpers that turn them into UI messages.

export type FieldErrors = Record<string, string>;

export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: FieldErrors;
  /** A machine-readable reason the server gave with its message ({"code": "no_extension", "message": "…"}). */
  readonly code: string | null;

  constructor(status: number, message: string, fieldErrors: FieldErrors = {}, code: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.code = code;
  }
}

export class NetworkError extends Error {
  constructor() {
    super("Can't reach the server. Check your connection and try again.");
    this.name = "NetworkError";
  }
}

export class TimeoutError extends Error {
  constructor() {
    super("The server took too long to respond. Try again.");
    this.name = "TimeoutError";
  }
}

type ValidationItem = { loc?: Array<string | number>; msg?: string };

/** An item's place in the request with the leading "body" or "query" dropped: empty when it is about the whole body. */
const fieldOf = (item: ValidationItem): string =>
  (item.loc ?? []).filter((part, i) => !(i === 0 && (part === "body" || part === "query"))).join(".");

/** The server's own words, without pydantic's "Value error, " in front. */
const cleanMessage = (msg: string): string => msg.replace(/^Value error, /, "");

/** FastAPI 422 detail[] -> { "department_extensions.billing": "String should match…" }. */
export function parseFieldErrors(detail: unknown): FieldErrors {
  if (!Array.isArray(detail)) return {};
  const out: FieldErrors = {};
  for (const item of detail as ValidationItem[]) {
    const key = fieldOf(item);
    if (key && item.msg && !(key in out)) out[key] = cleanMessage(item.msg);
  }
  return out;
}

/** The first message in a 422 detail[] about the request as a whole (a model validator's, loc ["body"]). No field
 * shows it, so it becomes the error's message. */
export function bodyMessage(detail: unknown): string | null {
  if (!Array.isArray(detail)) return null;
  for (const item of detail as ValidationItem[]) {
    if (!fieldOf(item) && item.msg) return cleanMessage(item.msg);
  }
  return null;
}

export async function apiErrorFrom(resp: Response): Promise<ApiError> {
  let detail: unknown = null;
  try {
    detail = (await resp.json())?.detail;
  } catch {
    /* empty or non-JSON body (e.g. a proxy error page) */
  }
  if (typeof detail === "string") return new ApiError(resp.status, detail);
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const { code, message } = detail as { code?: unknown; message?: unknown };
    if (typeof code === "string") {
      return new ApiError(resp.status, typeof message === "string" ? message : defaultMessage(resp.status), {}, code);
    }
  }
  const fields = parseFieldErrors(detail);
  const whole = bodyMessage(detail);
  if (whole) return new ApiError(resp.status, whole, fields);
  if (Object.keys(fields).length) return new ApiError(resp.status, "Please fix the highlighted fields.", fields);
  return new ApiError(resp.status, defaultMessage(resp.status));
}

function defaultMessage(status: number): string {
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 403) return "You don't have permission to do that.";
  if (status === 404) return "Not found. It may have been removed.";
  if (status === 409) return "That conflicts with an existing record.";
  if (status === 429) return "Too many requests. Wait a minute and try again.";
  if (status >= 500) return "The server hit a problem. Try again in a moment.";
  return `Request failed (${status}).`;
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return "Something went wrong. Try again.";
}

export function isStatus(error: unknown, status: number): boolean {
  return error instanceof ApiError && error.status === status;
}
