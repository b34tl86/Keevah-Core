import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { BackupStatus, Incidents, TestAlertResult } from "@/types/api";

export type CheckStatus = "ok" | "warning" | "error" | "not_configured";

export interface HealthCheck {
  name: string;
  label: string;
  status: CheckStatus;
  detail: string;
}

export interface SystemStatus {
  version: string;
  environment: "development" | "production";
  live_model: string;
  summary_model: string;
  checks: HealthCheck[];
}

/** GET/PUT /api/system/security-policy. Saving replaces the whole policy. */
export interface SecurityPolicy {
  lockout_threshold: number;
  lockout_minutes: number;
  password_min_length: number;
  password_require_mix: boolean;
  access_minutes: number;
  session_days: number;
  /** Admins and super admins must use an authenticator app to sign in. */
  require_two_step_for_admins: boolean;
}

/** The platform email server (GET/PUT /api/system/email-settings). Recipients are set per organisation. */
export interface SystemEmailSettings {
  smtp_host: string | null;
  smtp_port: number | null;
  smtp_username: string | null;
  smtp_from_email: string | null;
  smtp_use_tls: boolean;
  has_smtp_password: boolean;
}

export interface SystemEmailSettingsUpdate {
  smtp_host?: string | null;
  smtp_port?: number | null;
  smtp_username?: string | null;
  smtp_password?: string | null;
  smtp_from_email?: string | null;
  smtp_use_tls?: boolean;
}

export interface SmtpTestResult {
  ok: boolean;
  detail: string;
}

export type ExternalCheck = "gemini" | "asterisk";

/** GET/PUT /api/system/ai-models: the Gemini models every call uses. Saving replaces all three. */
export interface AiModels {
  live_model: string;
  summary_model: string;
  summary_fallback_model: string | null;
}

/** GET/PUT /api/system/gemini-key: whether there is a key, where it comes from (server: .env), its last four characters. */
export interface GeminiKeyState {
  configured: boolean;
  source: "dashboard" | "server" | null;
  last4: string | null;
}

export const systemKeys = {
  status: ["system", "status"] as const,
  policy: ["system", "security-policy"] as const,
  emailSettings: ["system", "email-settings"] as const,
  aiModels: ["system", "ai-models"] as const,
  geminiKey: ["system", "gemini-key"] as const,
  backups: ["system", "backups"] as const,
  incidents: ["system", "incidents"] as const,
};

/** System page → Alerts lists what is open and what closed in these last days. */
export const INCIDENT_DAYS = 30;

/** Super admins only. Local checks run on every load, so the page never shows a stale "OK". */
export const systemStatusQuery = () =>
  queryOptions({
    queryKey: systemKeys.status,
    queryFn: ({ signal }) => api.get<SystemStatus>("/api/system/status", undefined, signal),
    staleTime: 0,
  });

export const securityPolicyQuery = () =>
  queryOptions({
    queryKey: systemKeys.policy,
    queryFn: ({ signal }) => api.get<SecurityPolicy>("/api/system/security-policy", undefined, signal),
  });

export const emailSettingsQuery = () =>
  queryOptions({
    queryKey: systemKeys.emailSettings,
    queryFn: ({ signal }) => api.get<SystemEmailSettings>("/api/system/email-settings", undefined, signal),
  });

export const geminiKeyQuery = () =>
  queryOptions({
    queryKey: systemKeys.geminiKey,
    queryFn: ({ signal }) => api.get<GeminiKeyState>("/api/system/gemini-key", undefined, signal),
  });

export const aiModelsQuery = () =>
  queryOptions({
    queryKey: systemKeys.aiModels,
    queryFn: ({ signal }) => api.get<AiModels>("/api/system/ai-models", undefined, signal),
  });

/** Asked again on every visit: a stale "last backup" would hide a failed night. */
export const backupsQuery = () =>
  queryOptions({
    queryKey: systemKeys.backups,
    queryFn: ({ signal }) => api.get<BackupStatus>("/api/system/backups", undefined, signal),
    staleTime: 0,
  });

export const incidentsQuery = () =>
  queryOptions({
    queryKey: systemKeys.incidents,
    queryFn: ({ signal }) => api.get<Incidents>("/api/system/incidents", { days: INCIDENT_DAYS }, signal),
    staleTime: 0,
  });

export const systemApi = {
  /** Calls an outside service (seconds, uses quota), so it only runs when asked. */
  runCheck: (target: ExternalCheck) => api.post<{ checks: HealthCheck[] }>(`/api/system/checks/${target}`),
  savePolicy: (body: SecurityPolicy) => api.put<SecurityPolicy>("/api/system/security-policy", body),
  saveEmailSettings: (body: SystemEmailSettingsUpdate) =>
    api.put<SystemEmailSettings>("/api/system/email-settings", body),
  testSmtp: () => api.post<SmtpTestResult>("/api/system/test-smtp"),
  saveAiModels: (body: AiModels) => api.put<AiModels>("/api/system/ai-models", body),
  /** Checked with Google first: 422 (on api_key) when Google refuses it. Saved as entered when Google can't be reached. */
  saveGeminiKey: (apiKey: string) => api.put<GeminiKeyState>("/api/system/gemini-key", { api_key: apiKey }),
  /** 202: the backup starts once the request is answered; GET /backups shows how it went. 409 while one runs. */
  runBackup: () => api.post<{ started: boolean }>("/api/system/backups/run"),
  /** Emails every active super admin, the way outage alerts go. */
  sendTestAlert: () => api.post<TestAlertResult>("/api/system/alerts/test"),
};

// ------------------------------------------------------------------ updates (System health → Updates)

export interface ReleaseNote {
  version: string;
  date: string | null;
  /** The release's CHANGELOG section, as Markdown. */
  body: string;
}

export type UpdateStep = "fetching" | "installing" | "rolling_back" | "done";
export type UpdateOutcome = "succeeded" | "rolled_back" | "failed";

/** GET /api/system/updates. Times are UTC without a zone, as everywhere in the API. */
export interface UpdatesView {
  /** Only on a server set up with scripts/install.sh. */
  available: boolean;
  installed: string;
  check: { at: string; ok: boolean; error: string | null; last_ok_at: string | null } | null;
  /** The newest release, when it's newer than what's installed. */
  latest: string | null;
  notes: ReleaseNote[];
  scheduled: { at: string; version: string; by: string | null } | null;
  /** Backing up, then waiting for the updater to start; `error` when it stopped there. */
  preparing: { version: string; step: "backing_up" | "requesting" | "waiting" | "stopped"; error: string | null; at: string } | null;
  /** The updater's current or last run. */
  run: {
    id: string;
    from: string | null;
    to: string | null;
    step: UpdateStep;
    outcome: UpdateOutcome | null;
    detail: string | null;
    started_at: string | null;
    finished_at: string | null;
  } | null;
  log: string[];
  live_calls: number;
  /** A backup is taken before installing. */
  backups: boolean;
  /** For a private repository: a saved GitHub token (never sent back), shown by its last four characters. */
  github_token: { configured: boolean; last4: string | null };
}

export const updatesKey = ["system", "updates"] as const;

export const updatesQuery = () =>
  queryOptions({
    queryKey: updatesKey,
    queryFn: ({ signal }) => api.get<UpdatesView>("/api/system/updates", undefined, signal),
    staleTime: 0,
  });

export const updatesApi = {
  /** Asks GitHub now (10 a minute). */
  check: () => api.post<UpdatesView>("/api/system/updates/check"),
  /** Now, or at `at` (UTC ISO). 400 on current_password, 422 on at, 409 when up to date or one is under way. */
  update: (body: { current_password: string; at?: string }) => api.post<UpdatesView>("/api/system/updates", body),
  cancelScheduled: () => api.delete<void>("/api/system/updates/scheduled"),
  /** Tried with GitHub first (422 on token when GitHub turns it away), then the releases are checked with it. */
  saveToken: (token: string) => api.put<UpdatesView>("/api/system/updates/github-token", { token }),
  removeToken: () => api.delete<UpdatesView>("/api/system/updates/github-token"),
};
