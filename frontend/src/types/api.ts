// Shapes returned by the FastAPI backend (backend/schemas/*). Hand-written: the API is small.
// Timestamps are naive-UTC ISO strings; parse them with lib/format.ts parseUtc().

export type Role = "super_admin" | "admin" | "viewer";
export type Disposition = "completed" | "transferred" | "voicemail" | "abandoned";
export type LiveStatus = "answered" | "in_progress" | "transferring" | "voicemail" | "ending" | "ended";
export type Speaker = "ai" | "caller";

/** GET /auth/me */
export interface Me {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  tenant_id: number | null;
  tenant_name: string | null;
  /** Show dates and times in this zone: the organisation's, or UTC for super admins. */
  time_zone: string;
  /** International format, e.g. "+971501234567". */
  phone: string | null;
}

/** GET /api/metrics */
export interface Metrics {
  calls_today: number;
  active_calls: number;
  avg_duration_seconds: number;
  transfer_rate: number;
}

/** SSE /api/events/calls and GET /api/live-calls. Fields fill in as the call goes on. */
export interface LiveCall {
  call_uuid: string;
  tenant_id: number;
  caller_id?: string | null;
  caller_name?: string | null;
  caller_company?: string | null;
  intent?: string | null;
  department?: string | null;
  status?: LiveStatus | null;
  started_at?: string | null;
}

/** CallLogOut */
export interface CallLog {
  id: number;
  tenant_id: number;
  call_uuid: string | null;
  caller_id: string;
  caller_name: string | null;
  caller_company: string | null;
  reference_number: string | null;
  intent_detected: string | null;
  disposition: Disposition;
  duration_seconds: number;
  started_at: string;
  ended_at: string | null;
  transferred_to_extension: string | null;
  transfer_warm: boolean;
  /** When someone marked the message as returned; null when it is still waiting (or the call left none). */
  returned_at: string | null;
  created_at: string;
}

export interface TranscriptEntry {
  speaker: Speaker;
  text: string;
  timestamp_ms: number;
}

/** CallLogDetail */
export interface CallLogDetail extends CallLog {
  ai_summary: string | null;
  action_items: string[] | null;
  callback_number: string | null;
  voicemail_message: string | null;
  /** Why the call ended, from the telephony service (e.g. "caller_hangup", "no_input"); absent on older calls. */
  end_reason?: string | null;
  transcripts: TranscriptEntry[];
}

export interface CallLogPage {
  items: CallLog[];
  total: number;
  page: number;
  page_size: number;
}

/** Query parameters accepted by GET /api/call-logs (and /export). */
export interface CallLogFilters {
  q?: string;
  disposition?: Disposition;
  date_from?: string;
  date_to?: string;
  caller_id?: string;
  caller_name?: string;
  caller_company?: string;
  reference_number?: string;
  tenant_id?: number;
}

/** UserOut */
export interface User {
  id: number;
  tenant_id: number | null;
  email: string;
  full_name: string;
  phone: string | null;
  role: Role;
  is_active: boolean;
  two_step_enabled: boolean;
  created_at: string;
  last_login_at: string | null;
  /** An emailed invite they haven't used yet; "failed": it couldn't be sent (or their address changed). */
  invite_status: "pending" | "failed" | null;
}

/** A password set now, or `invite`: they're emailed a link to choose their own (then no password). */
export interface UserCreate {
  email: string;
  password?: string;
  invite?: boolean;
  full_name: string;
  role: Role;
  tenant_id?: number | null;
  phone?: string | null;
}

export interface UserUpdate {
  full_name?: string;
  /** Changing it signs them out everywhere: it's how they sign in. */
  email?: string;
  /** null clears it. */
  phone?: string | null;
  role?: Role;
  is_active?: boolean;
  password?: string;
}

/** TenantOut. The AMI and SMTP passwords are write-only and never returned. */
export interface Tenant {
  id: number;
  name: string;
  subdomain: string;
  pbx_host: string;
  pbx_port: number;
  ami_username: string;
  ai_persona_prompt: string;
  ai_voice: string;
  receptionist_name: string | null;
  /** The AI notice every call opens with; null means the standard wording. It can't be turned off. */
  ai_notice_template?: string | null;
  noise_reduction: boolean;
  time_zone: string;
  opening_hours: Record<string, string[][]> | null;
  /** Delete call history older than this many days; null keeps it forever. */
  retention_days: number | null;
  /** Call handling: an agent's ring time, the longest call, and the silent-caller check-in and hang-up. */
  ring_seconds: number;
  max_call_minutes: number;
  silence_prompt_seconds: number;
  silence_hangup_seconds: number;
  ai_fallback_extension: string;
  department_extensions: Record<string, string>;
  /** Who gets this organisation's call summaries; the email server is set on the System page. */
  notification_email?: string | null;
  email_trigger?: "all" | "action_required";
  /** Off unless chosen: summary emails leave the transcript out. */
  email_include_transcript?: boolean;
  /** Phone wiring on Keevah's Asterisk (super admins set it): the trunk (PJSIP endpoint) and route (context). */
  asterisk_trunk?: string | null;
  asterisk_context?: string | null;
  is_active: boolean;
  /** Its admins and viewers see server status on their dashboard; only super admins change it. */
  show_server_status: boolean;
  created_at: string;
}

export interface TenantCreate {
  name: string;
  subdomain: string;
  pbx_host: string;
  pbx_port: number;
  ami_username: string;
  ami_password: string;
  ai_persona_prompt: string;
  ai_voice?: string;
  receptionist_name?: string | null;
  noise_reduction?: boolean;
  time_zone?: string;
  opening_hours?: Record<string, string[][]> | null;
  retention_days?: number | null;
  ring_seconds?: number;
  max_call_minutes?: number;
  silence_prompt_seconds?: number;
  silence_hangup_seconds?: number;
  ai_fallback_extension: string;
  department_extensions: Record<string, string>;
  notification_email?: string | null;
  email_trigger?: "all" | "action_required";
}

export type TenantUpdate = Partial<Omit<TenantCreate, "ami_password">> & {
  ami_password?: string;
  is_active?: boolean;
  show_server_status?: boolean;
  /** null or "": the standard wording. */
  ai_notice_template?: string | null;
  email_include_transcript?: boolean;
  /** Super admins only; null clears. */
  asterisk_trunk?: string | null;
  asterisk_context?: string | null;
};

/** GET /api/tenants/{id}/ai-notice: what callers hear first. */
export interface AiNotice {
  /** The words as callers hear them now. */
  text: string;
  /** No wording of the organisation's own is saved. */
  is_default: boolean;
  /** Recorded; until it is, the receptionist says it on each call. */
  audio_ready: boolean;
  /** Why the saved wording isn't used (callers hear the standard one), in the words saving it would use. */
  problem: string | null;
}

export interface VoiceInfo {
  id: string;
  name: string;
  gender: string;
  tone: string;
  description: string;
}

/** POST /api/tenants/{id}/test-pbx */
export interface PbxTestDraft {
  pbx_host?: string;
  pbx_port?: number;
  ami_username?: string;
  ami_password?: string;
}

export interface PbxTestResult {
  ok: boolean;
  detail: string;
}

/** POST /api/tenants/{id}/test-smtp */
export interface SmtpTestResult {
  ok: boolean;
  detail: string;
}

/** Knowledge base (backend/schemas/knowledge.py). A source is a document or a URL link; notes come separately. */
export type KnowledgeStatus = "ready" | "reading" | "failed" | "partial";

/** SourceOut */
export interface KnowledgeSource {
  id: number;
  kind: "document" | "link";
  /** A document's file name; a link's address without https://. */
  title: string;
  url: string | null;
  file_name: string | null;
  bytes: number;
  status: KnowledgeStatus;
  /** A plain line under the status: "Couldn't read page 7 (an image)", "Updating… 3 of about 6 pages". */
  status_detail: string | null;
  /** True while a link is being read or re-read (a re-read keeps status ready or partial). */
  is_reading: boolean;
  pages_read: number;
  pages_skipped: number;
  added_by_name: string | null;
  created_at: string;
  updated_at: string;
  read_at: string | null;
}

/** NoteOut */
export interface KnowledgeNote {
  id: number;
  text: string;
  status: KnowledgeStatus;
  status_detail: string | null;
  added_by_name: string | null;
  created_at: string;
  updated_at: string;
}

/** PageOut: one page of a document or a URL link, for "See the pages". */
export interface KnowledgePage {
  /** "page 3" for a document; the page's address for a link. */
  locator: string;
  title: string | null;
  /** "read", "failed" or "skipped". */
  status: string;
  reason: string | null;
}

/** QuestionOut: something callers asked that the knowledge base couldn't answer. */
export interface KnowledgeQuestion {
  id: number;
  text: string;
  times_asked: number;
  last_asked_at: string;
  last_outcome: Disposition | null;
}

/** SummaryOut */
export interface KnowledgeSummary {
  documents: number;
  /** Pages read from URL links. */
  pages: number;
  links: number;
  notes: number;
  last_change_at: string | null;
}

/** KnowledgeOut: GET /api/knowledge */
export interface Knowledge {
  summary: KnowledgeSummary;
  sources: KnowledgeSource[];
  notes: KnowledgeNote[];
  questions: KnowledgeQuestion[];
  has_knowledge: boolean;
}

/** AskOut: POST /api/knowledge/ask */
export interface AskAnswer {
  answer: string;
  sources: Array<{ title: string; locator: string; kind: "document" | "link" | "note" }>;
  found: boolean;
  ms: number;
}
