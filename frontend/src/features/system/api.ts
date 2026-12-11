import { queryOptions } from "@tanstack/react-query";
import { api, request } from "@/lib/api";
import { msSinceLastRefresh, refreshSession } from "@/lib/session";
import type { BackupDestination, BackupScope, BackupStatus, Incidents, TestAlertResult } from "@/types/api";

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
  /** This server's id (data/identity/, never in a backup). */
  server_id: string;
  /** The licence edition, in words: "Self-hosted". */
  edition: string;
  /** Saved secrets this server's key can't open (it's not the server they were entered on): enter them again. */
  reenter: Array<{ label: string; where: string; count: number }>;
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
  /** Read only: whether mail goes out encrypted (TLS, or port 465). */
  encrypted: boolean;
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
  helpKey: ["system", "help-key"] as const,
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

/** Ask for help's own key; not configured means it uses the calls' key. */
export const helpKeyQuery = () =>
  queryOptions({
    queryKey: systemKeys.helpKey,
    queryFn: ({ signal }) => api.get<GeminiKeyState>("/api/system/help-key", undefined, signal),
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
  saveHelpKey: (apiKey: string) => api.put<GeminiKeyState>("/api/system/help-key", { api_key: apiKey }),
  removeHelpKey: () => api.delete<GeminiKeyState>("/api/system/help-key"),
  /** 202: the backup starts once the request is answered; GET /backups shows its progress and how it went. 409
   * while one runs, when 10 are kept already (asking to keep it) or there isn't room; 429 within 10 minutes of the
   * last; 400 on a field. Without a body: everything, to the backup location. */
  runBackup: (body?: BackupNowRequest) => api.post<{ started: boolean }>("/api/system/backups/run", body),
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

/** "checking": a rollback's first checks; "restoring": its backup being restored; "health": the health check. */
export type UpdateStep = "checking" | "fetching" | "installing" | "restoring" | "health" | "rolling_back" | "done";
/** An update, or a rollback to an earlier version (Settings → Version). Runs from before 1.15 have none. */
export type RunAction = "update" | "rollback";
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
  scheduled: { at: string; version: string; by: string | null; backup: UpdateBackupChoice | null } | null;
  /** Backing up, then waiting for the updater to start; `error` when it stopped there. "download": the backup is
   * waiting to be downloaded, and the update carries on once it has been (`continue`). */
  preparing: {
    version: string;
    step: "backing_up" | "requesting" | "download" | "waiting" | "stopped";
    error: string | null;
    at: string;
    backup: UpdateBackupChoice | null;
    action?: RunAction;
  } | null;
  /** The backup taken before the last update. */
  backup_for: UpdateBackupTaken | null;
  /** The updater's current or last run. */
  run: {
    id: string;
    action?: RunAction | null;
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

/** Back up first: to the backup location, a one-off backup to download (Update now only), or none. */
export type UpdateBackupMode = "location" | "download" | "none";

export interface UpdateBackupChoice {
  mode: UpdateBackupMode;
  also_download: boolean;
  /** Booked without backups set up: one is taken if they're set up by the time it runs. */
  if_set_up: boolean;
}

export interface UpdateBackupTaken {
  version: string;
  name: string;
  label: string;
  at: string;
  /** Where it was saved ("the backup folder /srv/backups"); null for a backup that was only downloaded. */
  where: string | null;
  kept: boolean;
  download: { name: string; sha256: string | null; size_bytes: number | null } | null;
}

/** GET /api/system/updates/backup-plan: what Back up first would do. */
export interface UpdateBackupPlan {
  configured: boolean;
  /** The location's name, never its credentials. */
  location: string | null;
  free_bytes: number | null;
  needed_bytes: number | null;
  enough: boolean;
  warning: string | null;
  /** The last full backup to the location. */
  last_backup_at: string | null;
  /** An age public key is saved, so a one-off backup to download needs none typed in. */
  has_key: boolean;
  kept: number;
  kept_max: number;
}

export interface UpdateRequest {
  current_password: string;
  at?: string;
  backup?: UpdateBackupMode;
  also_download?: boolean;
  age_recipient?: string;
  confirm_no_backup?: boolean;
}

/** Rolling back: keep today's data (the code only), or restore the backup taken before the update. */
export type RollbackData = "keep" | "restore";

export interface RollbackTarget {
  version: string;
  installed_at: string | null;
  by: string | null;
  /** Runs on today's data; otherwise only restoring the backup goes back to it (`reason` says why). */
  compatible: boolean;
  reason: string | null;
  /** The backup taken when this version was updated away from. */
  backup: { name: string; label: string | null; at: string | null } | null;
  /** Calls since that backup: what restoring it loses. */
  calls_since: number | null;
}

/** GET /api/system/updates/versions: Settings → Version. */
export interface VersionsView {
  /** The installer's updater is set up; otherwise roll back by installing the previous package. */
  available: boolean;
  installed: string;
  installed_at: string | null;
  targets: RollbackTarget[];
  auto_rollback: boolean;
  /** The restore helper is installed, so a backup can be restored as part of a rollback. */
  restore_helper: boolean;
  releases_url: string;
}

export const versionsKey = ["system", "updates", "versions"] as const;
export const versionsQuery = () =>
  queryOptions({
    queryKey: versionsKey,
    queryFn: ({ signal }) => api.get<VersionsView>("/api/system/updates/versions", undefined, signal),
    staleTime: 0,
  });

export const updatesKey = ["system", "updates"] as const;
export const updateBackupPlanKey = ["system", "updates", "backup-plan"] as const;

export const updateBackupPlanQuery = () =>
  queryOptions({
    queryKey: updateBackupPlanKey,
    queryFn: ({ signal }) => api.get<UpdateBackupPlan>("/api/system/updates/backup-plan", undefined, signal),
    staleTime: 30_000,
  });

export const updatesQuery = () =>
  queryOptions({
    queryKey: updatesKey,
    queryFn: ({ signal }) => api.get<UpdatesView>("/api/system/updates", undefined, signal),
    staleTime: 0,
  });

export const updatesApi = {
  /** Asks GitHub now (10 a minute). */
  check: () => api.post<UpdatesView>("/api/system/updates/check"),
  /** Now, or at `at` (UTC ISO). 400 on current_password, 422 on at or a backup field, 409 when up to date or one
   * is under way. */
  update: (body: UpdateRequest) => api.post<UpdatesView>("/api/system/updates", body),
  /** The backup was downloaded: go on with the update (409 while it's still waiting to be downloaded). */
  continueAfterDownload: () => api.post<UpdatesView>("/api/system/updates/continue"),
  /** Cancel an update waiting for its backup to be downloaded, or dismiss one that stopped. */
  cancelPreparing: () => api.delete<UpdatesView>("/api/system/updates/preparing"),
  /** 202: back to an earlier version. Restoring checks the backup with its key first (422 on key), which takes a while. */
  rollback: (body: { version: string; data: RollbackData; key?: string; current_password: string }) =>
    request<UpdatesView>("/api/system/updates/rollback", { method: "POST", body, timeoutMs: 15 * 60_000 }),
  setAutoRollback: (enabled: boolean) => api.put<VersionsView>("/api/system/updates/auto-rollback", { enabled }),
  cancelScheduled: () => api.delete<void>("/api/system/updates/scheduled"),
  /** Tried with GitHub first (422 on token when GitHub turns it away), then the releases are checked with it. */
  saveToken: (token: string) => api.put<UpdatesView>("/api/system/updates/github-token", { token }),
  removeToken: () => api.delete<UpdatesView>("/api/system/updates/github-token"),
};

// ------------------------------------------------------------------ backups (Settings → Backups)

export type BackupLocationKind = "folder" | "smb" | "s3";

/** A saved location as the API shows it: secrets only as has_*. */
export type BackupLocation =
  | { kind: "folder"; path: string }
  | { kind: "smb"; server: string; port: number; share: string; folder: string; username: string; has_password: boolean }
  | {
      kind: "s3";
      endpoint: string;
      region: string;
      bucket: string;
      prefix: string;
      access_key_id: string;
      has_secret_access_key: boolean;
    };

/** What's sent: a secret left out (undefined) keeps the saved one; "" removes it. */
export type BackupLocationInput =
  | { kind: "folder"; path: string }
  | { kind: "smb"; server: string; port: number; share: string; folder: string; username: string; password?: string }
  | {
      kind: "s3";
      endpoint: string;
      region: string;
      bucket: string;
      prefix: string;
      access_key_id: string;
      secret_access_key?: string;
    };

export interface BackupSchedule {
  every: "day" | "week" | "month";
  /** "HH:MM" */
  at: string;
  /** Monday 0 … Sunday 6. */
  weekday: number;
  /** 1–28. */
  monthday: number;
  /** An IANA zone; "" is the server's own time. */
  time_zone: string;
}

export interface BackupKeep {
  by: "count" | "days";
  count: number;
  days: number;
}

export interface BackupNotify {
  /** Empty: every super admin. */
  to: string[];
  failures_only: boolean;
}

export interface BackupSettings {
  location: BackupLocation | null;
  age_recipient: string;
  schedule: BackupSchedule;
  keep: BackupKeep;
  notify: BackupNotify;
  /** "server": still the .env values, until saved here. */
  source: "dashboard" | "server";
  configured: boolean;
}

export interface BackupSettingsUpdate {
  location: BackupLocationInput;
  age_recipient: string;
  schedule: BackupSchedule;
  keep: BackupKeep;
  notify: BackupNotify;
}

export interface BackupSettingsSaved {
  settings: BackupSettings;
  /** The location was changed: where backups went before, and how many are there. */
  moved_from: { location: string | null; copies: number } | null;
}

/** Why a folder can't be used, each with its own next step (Create folder only for folder_missing). */
export type LocationProblem =
  | "folder_missing"
  | "parent_missing"
  | "parent_not_writable"
  | "not_allowed"
  | "nas_not_mounted"
  | "not_a_folder"
  | "not_writable"
  | "invalid_path"
  | "no_room";

export interface LocationTestResult {
  ok: boolean;
  detail: string;
  free_bytes: number | null;
  needed_bytes: number | null;
  /** Older servers leave these out. */
  code?: LocationProblem | null;
  /** The folder is missing and Keevah may create it (POST /create-folder). */
  can_create?: boolean;
  /** A test that passed, with something to fix (a folder open to other users). */
  warning?: { code: "open_to_others"; detail: string } | null;
}

export interface BackupListItem {
  /** null for a run that failed (no archive). */
  name: string | null;
  at: string | null;
  size_bytes: number | null;
  ok: boolean;
  trigger: string | null;
  detail?: string | null;
  /** Made with Back up now; otherwise scheduled (or no record of it, as with backups made before 1.13). */
  manual?: boolean;
  label?: string | null;
  /** Who made it (a manual backup). */
  by?: string | null;
  /** Kept out of automatic clean-up until it's unpinned. */
  kept?: boolean;
  scope?: BackupScope;
  /** The organisation, for a backup of one organisation. */
  organisation?: string | null;
  sha256?: string | null;
}

export interface BackupList {
  location: string | null;
  items: BackupListItem[];
  /** The location couldn't be listed. */
  error: string | null;
  kept?: number;
  kept_max?: number;
}

export interface BackupNowRequest {
  scope: BackupScope;
  organisation_id?: number;
  destination: BackupDestination;
  label?: string;
  keep: boolean;
}

/** Before Back up now: whether one may start, and whether it fits. */
export interface BackupPreflight {
  configured: boolean;
  running: boolean;
  /** Seconds until another may start (one every 10 minutes); null: now. */
  wait_seconds: number | null;
  kept: number;
  kept_max: number;
  /** About how big the backup will be; null when it can't be told. */
  estimated_bytes: number | null;
  places: Array<{ where: string; free_bytes: number | null; needed_bytes: number; enough: boolean }>;
  enough: boolean;
  /** Not enough room somewhere, or the location can't be reached. */
  warning: string | null;
}

export interface RestoreSummary {
  created_at: string | null;
  app_version: string | null;
  edition: string;
  server_id: string | null;
  /** false: made on another server; its data comes back, its secrets don't. */
  same_server: boolean;
  files: number;
  knowledge_files: number;
  secrets: string | null;
}

export interface RestoreState {
  /** Who swaps the files in: the installer's helper, the packaged app's launcher, or nobody (restore by hand). */
  helper: "linux" | "launcher" | null;
  staged: RestoreSummary | null;
  pending: boolean;
  last: { id: string | null; step: string; outcome: "succeeded" | "failed" | "rolled_back" | null; detail: string | null; at?: string } | null;
  max_upload_bytes: number;
  chunk_bytes: number;
}

export const backupKeys = {
  settings: ["system", "backups", "settings"] as const,
  list: ["system", "backups", "list"] as const,
  restore: ["system", "backups", "restore"] as const,
};

export const backupSettingsQuery = () =>
  queryOptions({
    queryKey: backupKeys.settings,
    queryFn: ({ signal }) => api.get<BackupSettings>("/api/system/backups/settings", undefined, signal),
  });

/** Lists the location (a share or a bucket over the network): asked for on each visit. */
export const backupListQuery = () =>
  queryOptions({
    queryKey: backupKeys.list,
    queryFn: ({ signal }) => api.get<BackupList>("/api/system/backups/list", undefined, signal),
    staleTime: 0,
  });

export const restoreStateQuery = () =>
  queryOptions({
    queryKey: backupKeys.restore,
    queryFn: ({ signal }) => api.get<RestoreState>("/api/system/backups/restore", undefined, signal),
    staleTime: 0,
  });

export const backupsApi = {
  /** Tests the location first when it changed: 400 on location when the test fails. */
  saveSettings: (body: BackupSettingsUpdate) => api.put<BackupSettingsSaved>("/api/system/backups/settings", body),
  /** Reaches the location, writes and removes a probe file, checks its free space. 10 a minute. */
  testLocation: (location: BackupLocationInput) =>
    api.post<LocationTestResult>("/api/system/backups/test-location", { location }),
  /** Create folder: makes the missing backup folder (mode 700) on the Keevah server. */
  createFolder: (path: string) =>
    api.post<{ created: boolean; path: string }>("/api/system/backups/create-folder", {
      location: { kind: "folder", path },
    }),
  /** 202: copies the previous location's backups here, in the background (GET /backups shows progress). */
  copyPrevious: () => api.post<{ started: boolean }>("/api/system/backups/copy"),
  startUpload: (size: number) => api.post<{ id: string }>("/api/system/backups/restore/uploads", { size }),
  uploadChunk: (id: string, offset: number, chunk: Blob) =>
    request<{ received: number }>(`/api/system/backups/restore/uploads/${id}`, {
      method: "PUT",
      body: chunk,
      query: { offset },
      timeoutMs: 120_000,
    }),
  /** Decrypts with the private key (never stored) and checks every file. 400 on key with the reason. */
  check: (body: { upload_id?: string; backup?: string; key: string }) =>
    request<RestoreSummary>("/api/system/backups/restore/check", { method: "POST", body, timeoutMs: 15 * 60_000 }),
  /** 202: the restore helper stops Keevah, swaps the backup in and starts it again. 400 on current_password. */
  restore: (current_password: string) => api.post<{ id: string }>("/api/system/backups/restore", { current_password }),
  discard: () => api.delete<void>("/api/system/backups/restore"),
  preflight: (choice: Pick<BackupNowRequest, "scope" | "organisation_id" | "destination">, signal?: AbortSignal) =>
    api.get<BackupPreflight>("/api/system/backups/preflight", { ...choice }, signal),
  /** Keep out of automatic clean-up (409 when 10 are kept already). */
  keep: (name: string) => api.put<{ kept: boolean }>(`/api/system/backups/archives/${encodeURIComponent(name)}/keep`),
  unpin: (name: string) => api.delete<{ kept: boolean }>(`/api/system/backups/archives/${encodeURIComponent(name)}/keep`),
  /** The encrypted file, as an attachment (its sha256 in X-Checksum-SHA256). */
  downloadUrl: (name: string) => `/api/system/backups/archives/${encodeURIComponent(name)}/download`,
};

/** Before following a download link (a plain navigation, so the browser saves the file as it arrives): renew the
 * session if it hasn't been lately, so the link doesn't meet an expired sign-in. */
export async function readyToDownload(): Promise<void> {
  if (msSinceLastRefresh() > 60_000) await refreshSession();
}
