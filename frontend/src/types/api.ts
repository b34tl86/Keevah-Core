// Shapes returned by the FastAPI backend (backend/schemas/*). Hand-written: the API is small.
// Timestamps are naive-UTC ISO strings; parse them with lib/format.ts parseUtc().
import type { Capability } from "@/lib/capabilities";

export type Role = "super_admin" | "admin" | "viewer";
/** "blocked": on a blocklist, turned away before the AI answered (issue #35); never usage. */
export type Disposition = "completed" | "transferred" | "voicemail" | "abandoned" | "blocked";
export type LiveStatus = "answered" | "in_progress" | "transferring" | "voicemail" | "meeting" | "ending" | "ended";
export type Speaker = "ai" | "caller";

/** A built-in role's key. Decide from capabilities, never from these: roles are data (Settings → Roles). */
export type MemberRole = "owner" | "admin" | "manager" | "receptionist" | "staff";
/** A role as the API names it: a built-in's key, or "custom" for one the organisation made (see role_name). */
export type RoleKey = MemberRole | "custom";

/** One organisation the person can use (switched on, accepted, organisation on). */
export interface MembershipSummary {
  tenant_id: number;
  tenant_name: string;
  role: RoleKey;
  role_name: string;
  time_zone: string;
  /** Their own phone there, which Take call rings. */
  extension: string | null;
  /** What the phone system sent as the caller ID name. */
  caller_id_name?: string | null;
  /** Who the caller ID belongs to on the staff list. */
  staff_match?: StaffMatch | null;
  staff_match_names?: string[] | null;
  staff_match_rule?: StaffMatchRule | null;
}

/** What the dashboard wears for an organisation (/auth/me active.branding). The logo URLs are used as given. */
export interface Branding {
  color_light: string | null;
  color_dark: string | null;
  color_sidebar: string | null;
  logo_light_url: string | null;
  logo_dark_url: string | null;
  /** A key of THEME_KEYS (src/theme/themes.ts); "keevah" for an organisation that hasn't chosen one. */
  theme: string;
  /** The accent as each mode uses it, readable under the theme's accent text; null: none set. */
  accent_light: string | null;
  accent_dark: string | null;
  /** fira_sans, inter, ibm_plex_sans, noto_sans, ibm_plex_sans_arabic or uploaded. */
  font: string;
  /** The uploaded font's @font-face files, when font is "uploaded". */
  font_faces: BrandFontFace[];
}

/** One @font-face of the uploaded font: weight is "400", or "300 700" for a variable font. */
export interface BrandFontFace {
  url: string;
  weight: string;
}

/** The organisation this tab is using, and what the person may do there. */
export interface ActiveOrganisation extends Omit<MembershipSummary, "role" | "role_name"> {
  /** null: an operator who named an organisation. */
  role: RoleKey | null;
  role_name: string | null;
  /** Sorted capability names (backend/permissions.py Cap). */
  capabilities: Capability[];
  /** Sorted; null: every department. */
  departments: string[] | null;
  /** Appointments is switched on for this organisation (an operator can switch it off, for everyone). */
  appointments_enabled: boolean;
  /** null: branding not allowed, or nothing set. */
  branding: Branding | null;
}

/** GET /auth/me?tenant_id= */
export interface Me {
  id: number;
  email: string;
  full_name: string;
  /** International format, e.g. "+971501234567". */
  phone: string | null;
  /** A platform operator: every capability in every organisation, and never a member of one. */
  is_super_admin: boolean;
  /** Usable memberships, by organisation name; [] for operators. */
  memberships: MembershipSummary[];
  /** The requested organisation if usable, else the first; null for operators who named none. */
  active: ActiveOrganisation | null;
  /** Show dates and times in this zone: the active organisation's, else the operator's own, else UTC. */
  time_zone: string;
  /** An operator's own zone as saved in My account; null when unset or for members. */
  own_time_zone?: string | null;
  /** @deprecated until Task 8a: "super_admin", or "admin"/"viewer" for the active role. Use is_super_admin and active. */
  role: Role;
  /** @deprecated: use active.tenant_id. */
  tenant_id: number | null;
  /** @deprecated: use active.tenant_name. */
  tenant_name: string | null;
}

/** GET /api/metrics */
export interface Metrics {
  calls_today: number;
  active_calls: number;
  avg_duration_seconds: number;
  transfer_rate: number;
}

/** SSE /api/events/calls and GET /api/live-calls. Fields fill in as the call goes on. */
/** One person in a meeting (backend live card): the caller, a colleague, a department or an outside number. */
export interface LivePerson {
  id: string;
  label: string;
  kind: "caller" | "staff" | "department" | "outside" | "keeva";
  state: "ringing" | "in" | "left" | "no_answer" | "declined" | "failed";
  joined_at?: string | null;
  user_id?: number | null;
}

export interface LiveMeeting {
  asked_by?: string | null;
  started_at?: string | null;
  max_people: number;
  people: LivePerson[];
  /** Keeva is in the room taking notes. */
  notes?: boolean;
}

export interface LiveCall {
  call_uuid: string;
  tenant_id: number;
  caller_id?: string | null;
  caller_name?: string | null;
  caller_company?: string | null;
  /** The company saved on the caller's contact (from the reception context); caller_company wins. */
  contact_company?: string | null;
  intent?: string | null;
  department?: string | null;
  status?: LiveStatus | null;
  started_at?: string | null;
  /** What the phone system sent as the caller ID name. */
  caller_id_name?: string | null;
  /** Who the caller ID belongs to on the staff list. */
  staff_match?: StaffMatch | null;
  staff_match_names?: string[] | null;
  staff_match_rule?: StaffMatchRule | null;
  /** Someone on the dashboard is putting the call through now (their name). */
  taken_by?: string | null;
  /** The caller is frustrated or stuck (issue #42): a receptionist may want to take the call. */
  needs_attention?: boolean | null;
  /** Why, in a few words ("Asked for a person"). */
  attention_reason?: string | null;
  /** Set once the call is a meeting (status "meeting"). */
  meeting?: LiveMeeting | null;
  /** When the caller started waiting on a transfer (ISO, UTC); absent when they are not waiting. */
  waiting_since?: string | null;
  /** This organisation's times, in seconds, for the wait to turn amber and red (sent while a caller waits). */
  wait_amber_seconds?: number | null;
  wait_red_seconds?: number | null;
}

/** backend/schemas/call_log.py StaffMatch: unavailable is a call that came without a staff list. */
export type StaffMatch = "recognised" | "ambiguous" | "not_recognised" | "unavailable";
/** How the caller ID matched: the extension itself, after a prefix, by its last digits, or by the caller ID name. */
export type StaffMatchRule = "extension" | "prefix" | "last_digits" | "name";

/** POST /api/tenants/{id}/staff-recognition/test */
export interface RecognitionTest {
  caller_id: string;
  caller_line_type?: "mobile" | "landline" | "international" | "withheld" | null;
  caller_recognition?: "recognised" | "asked" | "matched" | "none" | null;
  caller_name?: string | null;
  staff_directory?: StaffMember[];
  staff_extension_length?: number | null;
  staff_strip_prefixes?: string[];
  staff_match_caller_name?: boolean;
}

export interface RecognitionTestResult {
  status: Exclude<StaffMatch, "unavailable">;
  names: string[];
  rule: StaffMatchRule | null;
  digits: string;
}

export type TransferStyle = "cold" | "warm";

/**
 * One try at putting a caller through (backend/schemas/call_log.py TransferAttempt). put_through is a cold transfer;
 * accepted and declined are a warm one's answer (declined also when the caller hung up while a colleague who had
 * spoken was being asked); no_answer is nobody, or a recording, picking up.
 */
export interface TransferAttempt {
  /** null when the caller asked for a person who has no department. */
  department: string | null;
  /** The person asked for by name, when there was one; on a dial-out, the member of staff who dialled. */
  person?: string | null;
  /** "takeover": someone on the dashboard moved the call. */
  style: TransferStyle | "takeover";
  outcome: "put_through" | "accepted" | "declined" | "no_answer";
  /** The department's notes email is due after the call. */
  notes_due: boolean;
  /** A member of staff dialled out: the number (E.164, "+9715…"). Never counted as put through to staff. */
  dialled?: string | null;
  /** The saved contact's name for the dialled number, when there is one. */
  contact?: string | null;
  /** True when the transfer happened outside the office's opening hours (#82). */
  after_hours?: boolean;
  /** A takeover from the dashboard: who pressed it, and whether it went to the fallback or their own phone. */
  by?: string | null;
  reason?: "fallback" | "taken" | "sent" | null;
  /** When it happened (ISO 8601, UTC). */
  at?: string | null;
}

/** ContactOut: a number staff have dialled out to, or an admin saved. Settings → Contacts. */
export interface Contact {
  id: number;
  name: string;
  /** E.164, "+971501234567". */
  number: string;
  created_at: string;
  /** The member of staff who first dialled it, or the admin who added it. */
  created_by: string | null;
  last_dialled_at: string | null;
  last_dialled_by: string | null;
  times_dialled: number;
  /** Added by an admin, dialled by staff, or saved from a call (issue #41). */
  source: ContactSource;
  last_called_at: string | null;
  times_called: number;
  /** A different name a later caller gave: the admin accepts or dismisses it. */
  suggested_name: string | null;
  /** Numbers of contacts merged into this one, or added by hand (E.164), each labelled. */
  other_numbers: ContactNumber[];
  /** Kept permanently: the data retention period never removes it (#68). */
  kept: boolean;
  company: string | null;
  email: string | null;
  job_title: string | null;
  /** For staff only: never said to callers. */
  notes: string | null;
  /** How Keeva says the name, when it isn't said as written. */
  say_as: string | null;
  suggested_say_as: string | null;
  /** True for shared numbers such as landlines (#80): callers aren't identified by name upfront. */
  shared_number?: boolean;
  /** People who have called from this shared number. */
  shared_names?: Array<{ name: string; last_called_at?: string }> | null;
}

export type NumberLabel = "mobile" | "office" | "home" | "other";

export interface ContactNumber {
  number: string;
  label: NumberLabel;
}

/** POST /api/tenants/{id}/contacts/import. Rows that didn't work come back as problems; the others are saved. */
export interface ContactImportResult {
  added: number;
  updated: number;
  problems: Array<{ row: number; field: string; message: string }>;
}

export type ContactSource = "admin" | "dial_out" | "call";

/** One entry of GET and PUT /api/tenants/{id}/name-sounds. */
export interface NameSound {
  name: string;
  say_as: string;
}

/** POST and PUT /api/tenants/{id}/contacts. */
export interface ContactInput {
  name: string;
  number: string;
  company?: string | null;
  email?: string | null;
  job_title?: string | null;
  notes?: string | null;
  say_as?: string | null;
  other_numbers?: ContactNumber[] | null;
  kept?: boolean | null;
  shared_number?: boolean | null;
}

/** GET and PUT /api/tenants/{id}/caller-settings: returning callers (issue #41). */
export interface CallerSettings {
  recognise_callers: boolean;
  recognise_landline_callers?: boolean;
  recognise_days: number;
  save_caller_contacts: boolean;
  /** Digits of the country code local numbers are read with: "971" for the UAE. */
  country_code: string;
}

/** One person callers can ask for by name (backend StaffMember). */
export interface StaffMember {
  name: string;
  extension: string;
  department: string | null;
  /** Optional, unique in the organisation ignoring case; null when not set. */
  email?: string | null;
  /** Their call notes (#74): after every call put through to them or their department, only when they say yes (a
   * warm transfer asks), or never. Always and Ask need their email. Missing: never. */
  send_notes?: SendNotes;
}

export type SendNotes = "never" | "always" | "ask";

/** A department's notes address from before #74 that matches nobody on the staff directory: it still gets the
 * department's notes until it's given to someone there, or stopped. */
export interface NotesToSort {
  department: string;
  email: string;
  send_notes: SendNotes;
}

/** CallLogOut */
export interface CallLog {
  id: number;
  tenant_id: number;
  call_uuid: string | null;
  caller_id: string;
  caller_line_type?: "mobile" | "landline" | "international" | "withheld" | null;
  caller_recognition?: "recognised" | "asked" | "matched" | "none" | null;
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
  /** Every try at putting the caller through, in order; empty for calls from before they were recorded. */
  transfer_attempts: TransferAttempt[];
  /** When someone marked the message as returned; null when it is still waiting (or the call left none). */
  returned_at: string | null;
  /** A test call placed from Setup: never counted in usage or the dashboard. */
  is_test: boolean;
  /** Language codes spoken on the call (#54); null when unknown (older calls). */
  languages: string[] | null;
  /** The number the caller left to be called back on (or a note about it); null when they left none. */
  callback_number: string | null;
  /** The company saved on the caller's contact; the call's own caller_company wins where both exist. */
  contact_company?: string | null;
  /** The caller tried to get the receptionist's instructions or settings out of it (issue #7). */
  flagged?: boolean;
  /** Likely spam (issue #35), and why; null or absent when the call doesn't look like spam. */
  spam_reason?: SpamReason | null;
  /** The caller was frustrated or stuck, and Keeva flagged the call (issue #42). */
  needs_attention?: boolean;
  /** The caller was returning a colleague's missed call (#58); null or absent otherwise. */
  return_call?: ReturnCall | null;
  /** "meeting" when the call became a meeting (#57); its record is in `meeting`. */
  kind: "call" | "meeting";
  meeting: MeetingRecord | null;
  created_at: string;
}

/** How a meeting went (#57): who asked, who came and how it ended. */
export interface MeetingRecord {
  asked_by: string;
  asked_by_user_id: number | null;
  via: "dashboard" | "phone";
  asked_by_extension: string | null;
  started_at: string;
  ended_at: string;
  end_reason: "last_left" | "ended" | "lost";
  ended_by: string | null;
  notes: boolean;
  notes_started_at: string | null;
  notes_ended_reason: "asked" | "limit" | "meeting_ended" | "failed" | null;
  email: "sent" | "no_address" | "no_tls" | "not_allowed" | "failed" | null;
  people: MeetingPerson[];
}

export interface MeetingPerson {
  label: string;
  kind: "caller" | "staff" | "department" | "outside" | "keeva";
  number: string | null;
  added_by: string | null;
  outcome: "joined" | "no_answer" | "declined" | "failed";
  joined_at: string | null;
  left_at: string | null;
  dropped_by: string | null;
}

/** What a return call was: the colleague's extension, whether the caller confirmed it, and how it ended. */
export interface ReturnCall {
  extension: string;
  confirmed: boolean | null;
  outcome: "put_through" | "message" | "declined" | null;
}

/** GET /api/tenants/{id}/return-calls, and the answer to its reconnect. */
export interface ReturnCallStatus {
  enabled: boolean;
  state: "off" | "connecting" | "connected" | "reconnecting" | "stopped";
  detail: string | null;
  last_event_at: string | null;
  events_24h: number;
  no_records_warning: string | null;
}

export type ReturnCallWindowHours = 24 | 48 | 72;

export type SpamReason = "no_speech" | "short_repeat" | "many_calls";

/** One number or prefix on an organisation's block or allow list, or the platform's blocklist (issue #35). */
export interface BlockEntry {
  id: number;
  list: "block" | "allow";
  kind: "number" | "prefix";
  /** As it was typed (or as the call showed it). */
  number: string;
  note: string | null;
  /** Typed in Settings, blocked from a call, or added by auto-block. */
  source: "manual" | "call" | "auto";
  created_at: string;
  created_by: string | null;
  blocked_calls: number;
  last_blocked_at: string | null;
}

export type BlockedCallAction = "hang_up" | "message" | "fallback";

export interface BlockingSettings {
  action: BlockedCallAction;
  /** The organisation's wording for the message; null means default_message. */
  message: string | null;
  default_message: string;
  auto_block: boolean;
  has_fallback: boolean;
}

/** GET /api/tenants/{id}/call-blocking */
export interface CallBlocking {
  entries: BlockEntry[];
  settings: BlockingSettings;
  /** Numbers and prefixes the platform blocks for every organisation. */
  platform_entries: number;
}

/** Notice frustrated callers: "offer" a person, or "transfer" (put them through straight away). */
export type FrustrationAction = "offer" | "transfer";

export interface SecurityFlag {
  kind: "asked_for_instructions";
  text: string | null;
  timestamp_ms: number | null;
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
  voicemail_message: string | null;
  /** Why the call ended, from the telephony service (e.g. "caller_hangup", "no_input"); absent on older calls. */
  end_reason?: string | null;
  /** The caller ID name the phone system sent, and who the caller ID belonged to on the staff list (absent on older
   * calls). */
  caller_id_name?: string | null;
  staff_match?: StaffMatch | null;
  staff_match_names?: string[] | null;
  staff_match_rule?: StaffMatchRule | null;
  /** What the caller said when they asked for the instructions; text is null when only the summary noticed. */
  security_flags?: SecurityFlag[] | null;
  /** Why the call needed attention, in a few words ("Asked for a person"); absent when it didn't. */
  attention_reason?: string | null;
  /** The organisation's receptionist name now (calls don't record it); null when it has none. */
  receptionist_name: string | null;
  transcripts: TranscriptEntry[];
  /** True: transcripts is empty because this person may not read transcripts. */
  transcripts_hidden?: boolean;
  /** Call recording (#32): whether the call was recorded and for how long, or why it wasn't. Never a file name. */
  recording?: CallRecording | null;
}

export interface CallRecording {
  state: "recorded" | "not_recorded";
  seconds: number | null;
  reason: string | null;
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
  flagged?: boolean;
  /** Only calls flagged as likely spam. */
  spam?: boolean;
  needs_attention?: boolean;
  /** Only calls where the caller was returning a colleague's missed call. */
  return_calls?: boolean;
  /** Only calls that became a meeting (#57). */
  meetings?: boolean;
  date_from?: string;
  date_to?: string;
  caller_id?: string;
  caller_name?: string;
  caller_company?: string;
  reference_number?: string;
  /** Two-letter language code spoken on the call (#54). */
  language?: string;
  tenant_id?: number;
}

/** AccountOut (GET /api/users, operators only): one login across the platform. */
export interface Account {
  id: number;
  email: string;
  full_name: string;
  phone: string | null;
  is_super_admin: boolean;
  /** Off: switched off everywhere by an operator. */
  is_active: boolean;
  two_step_enabled: boolean;
  created_at: string;
  last_login_at: string | null;
  /** How many organisations they belong to (0 for operators). */
  organisations: number;
}

/** POST /api/users: a new operator (super admin). People in organisations are invited from Members. */
export interface OperatorCreate {
  email: string;
  full_name: string;
  password: string;
  phone?: string | null;
}

export interface AccountUpdate {
  full_name?: string;
  /** Changing it signs them out everywhere: it's how they sign in. */
  email?: string;
  /** null clears it. */
  phone?: string | null;
  password?: string;
  is_active?: boolean;
}

/**
 * How one department takes a transfer (backend/schemas/tenant.py DepartmentOptions). A department with none saved is
 * warm and rings its own extension. Call notes are set per person in the staff directory (#74).
 */
export type DepartmentHoursMode = "office" | "always" | "custom";

export interface DepartmentOptions {
  transfer: TransferStyle;
  /** "fallback": the call rings the fallback extension, and the receptionist still names the department. */
  ring?: "department" | "fallback";
  hours_mode?: DepartmentHoursMode;
  opening_hours?: Record<string, string[][]> | null;
  after_hours_reasons?: string | null;
  backup_number?: string | null;
}

// ---- Waiting audio (backend/schemas/waiting_audio.py): what callers hear while they wait.
export type WaitingSource = "tone" | "music" | "custom" | "silence";

/** One message between the music: typed (spoken in the receptionist's voice) or an uploaded recording. */
export interface WaitingMessage {
  text?: string | null;
  file_id?: number | null;
}

export interface WaitingChoice {
  source: WaitingSource;
  /** A built-in track's id, with source "music". */
  track?: string | null;
  /** An upload's id, with source "custom". */
  file_id?: number | null;
}

export interface WaitingAudioSetting {
  default: WaitingChoice & { messages: WaitingMessage[]; message_every: number };
  /** A department's own; messages: whether the organisation's messages play between it. */
  departments: Record<string, WaitingChoice & { messages: boolean }>;
}

export interface WaitingFile {
  id: number;
  kind: "music" | "message";
  name: string;
  duration_ms: number;
  rights_confirmed: boolean;
  uploaded_by: string | null;
  created_at: string;
  /** Chosen somewhere: it can't be deleted until something else is. */
  in_use: boolean;
}

export interface WaitingAudio {
  files: WaitingFile[];
  tracks: Array<{ id: string; name: string }>;
  /** The file types this server can convert now: WAV always; MP3, M4A and OGG with ffmpeg. */
  formats: string[];
  max_bytes: number;
  max_seconds: number;
  message_max_seconds: number;
  /** Typed messages not recorded yet (left out of calls until they are). */
  unrecorded: string[];
}

/** Who on the staff directory "Email this call to a member" offers (backend tenants.staff_share_mode). */
export type StaffShareMode = "off" | "domains" | "anyone";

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
  /** The AI notice every call opens with; null means the standard wording. */
  ai_notice_template?: string | null;
  /** Off is a compliance decision for the organisation: in many places, disclosing an AI call and recording is a
   * legal requirement. On by default. */
  ai_notice_enabled?: boolean;
  noise_reduction: boolean;
  /** Call summaries are written in English whatever language the caller spoke; the transcript stays as spoken. */
  english_summaries: boolean;
  time_zone: string;
  opening_hours: Record<string, string[][]> | null;
  /** Delete call history older than this many days; null keeps it forever. */
  retention_days: number | null;
  /** Audit lines of who opened a call are removed after this many days (30, 90, 180 or 365); null keeps them. */
  activity_view_days?: number | null;
  /** Call handling: an agent's ring time, the longest call, and the silent-caller check-in and hang-up. */
  ring_seconds: number;
  max_call_minutes: number;
  silence_prompt_seconds: number;
  silence_hangup_seconds: number;
  /** The reception view: a waiting caller turns amber, then red, after these many seconds. */
  wait_amber_seconds: number;
  wait_red_seconds: number;
  ai_fallback_extension: string;
  department_extensions: Record<string, string>;
  /** By department name; a department missing here takes the defaults. */
  department_options?: Record<string, DepartmentOptions>;
  /** The people callers can ask for by name. */
  staff_directory: StaffMember[];
  /** settings.view: departments still sending notes to an address from before #74 that matches nobody. */
  notes_to_sort?: NotesToSort[];
  /** Staff recognition: a longer caller ID matches by its last this-many digits; null: only the extension itself. */
  staff_extension_length?: number | null;
  /** Digits the phone system may put before an extension in the caller ID. */
  staff_strip_prefixes?: string[];
  /** The caller ID name may name the person when the number matches nobody. */
  staff_match_caller_name?: boolean;
  /** Who on the staff directory a call can be emailed to: nobody, staff at the Owners' and Admins' own domains (the
   * default), or everyone with an address. */
  staff_share_mode?: StaffShareMode;
  /** Staff-directory people can be sent a call's transcript too (off unless turned on). */
  staff_transcripts?: boolean;
  /** Staff calling from their extension can ask Keevah to dial a UAE number, after keying in their PIN. */
  dial_out_enabled: boolean;
  /** Staff may send a call in progress to the fallback extension from the dashboard. */
  allow_live_transfer?: boolean;
  /** Callers returning a missed call are put through to the colleague who rang them (#58). */
  return_calls_enabled?: boolean;
  /** How far back a missed call still counts as one to return. */
  return_calls_window_hours?: ReturnCallWindowHours;
  /** Staff can bring others into a live call (#57), and the most people one holds (3 to 10). */
  meetings_enabled?: boolean;
  meetings_max_people?: number;
  /** The longest Keeva takes notes in a meeting, in minutes (10 to 60). */
  meetings_notes_minutes?: number;
  /** Call recording (#32): on or off, how long recordings are kept (30/90/180/365 days; null until deleted), the
   * departments that are never recorded, and whether backups include the recordings. */
  call_recording_enabled?: boolean;
  call_recording_keep_days?: 30 | 90 | 180 | 365 | null;
  call_recording_excluded_departments?: string[];
  call_recording_in_backups?: boolean;
  /** Keeva notices frustrated or stuck callers and flags their calls (on by default). */
  frustration_detection?: boolean;
  /** What she does then: offer a person, or put them through straight away. */
  frustration_action?: FrustrationAction;
  /** A caller pressing 0 reaches the fallback extension (off by default). */
  press_zero_enabled?: boolean;
  after_hours_press_zero_department?: string | null;
  /** 0–4 digits put in front of every outside number, for a PBX that needs "9" for an outside line. */
  outside_line_prefix: string;
  /** The staff names that have a dial-out PIN. The PIN itself is never sent back. */
  staff_with_pin: string[];
  /** What callers hear while they wait; null: the hold tone, no messages. */
  waiting_audio?: WaitingAudioSetting | null;
  /** Who gets this organisation's call summaries; the email server is set on the System page. */
  notification_email?: string | null;
  email_trigger?: "all" | "action_required";
  /** Off unless chosen: summary emails leave the transcript out. */
  email_include_transcript?: boolean;
  /** Domains whose members get a scheduled report as a file; empty: links only. */
  report_attachment_domains?: string[];
  /** Phone wiring on Keevah's Asterisk (super admins set it): the trunk (PJSIP endpoint) and route (context). */
  asterisk_trunk?: string | null;
  asterisk_context?: string | null;
  /** The AI receptionist's SIP extension on the PBX, which Keevah's Asterisk registers as (super admins set it). */
  sip_extension?: string | null;
  /** A SIP password is saved for it; the password itself is never sent back. */
  has_sip_password?: boolean;
  is_active: boolean;
  /** Its admins and viewers see server status on their dashboard; only super admins change it. */
  show_server_status: boolean;
  /** Appointments is on for this organisation; only operators change it. */
  appointments_enabled: boolean;
  /** Branding is allowed for this organisation; only super admins change it (#22). */
  branding_allowed: boolean;
  created_at: string;
  /** No active Owner: an operator needs to invite or promote one (operators' list). */
  needs_owner?: boolean;
}

/** TenantCreate.owner: the organisation's first Owner, invited by email (or, with invite false, given a password). */
export interface FirstOwner {
  email: string;
  full_name: string;
  invite: boolean;
  password?: string;
}

export interface TenantCreate {
  /** Optional: an organisation can start with no Owner and get one later from Members. */
  owner?: FirstOwner;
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
  english_summaries?: boolean;
  time_zone?: string;
  opening_hours?: Record<string, string[][]> | null;
  retention_days?: number | null;
  activity_view_days?: number | null;
  ring_seconds?: number;
  max_call_minutes?: number;
  silence_prompt_seconds?: number;
  silence_hangup_seconds?: number;
  wait_amber_seconds?: number;
  wait_red_seconds?: number;
  ai_fallback_extension: string;
  department_extensions: Record<string, string>;
  notification_email?: string | null;
  email_trigger?: "all" | "action_required";
}

export type TenantUpdate = Partial<Omit<TenantCreate, "ami_password" | "owner">> & {
  ami_password?: string;
  /** Super admins: the AI's SIP extension ("" or null removes it) and its password (leave out to keep it). */
  sip_extension?: string | null;
  sip_password?: string;
  is_active?: boolean;
  show_server_status?: boolean;
  appointments_enabled?: boolean;
  branding_allowed?: boolean;
  /** null or "": the standard wording. */
  ai_notice_template?: string | null;
  ai_notice_enabled?: boolean;
  email_include_transcript?: boolean;
  /** Domains whose members get a scheduled report as a file; empty: links only. */
  report_attachment_domains?: string[];
  /** Replaces the saved options. Options for a department not in department_extensions are refused (422). */
  department_options?: Record<string, DepartmentOptions>;
  /** Replaces the saved list. Anyone no longer on it loses their dial-out PIN. */
  staff_directory?: StaffMember[];
  /** Stops these departments' notes addresses from before #74 (notes_to_sort). */
  stop_department_notes?: string[];
  /** 2–10, or null for none. */
  staff_extension_length?: number | null;
  /** Up to 10, digits only. */
  staff_strip_prefixes?: string[];
  staff_match_caller_name?: boolean;
  /** settings.sharing only; audited as tenant.staff_share_mode_changed. */
  staff_share_mode?: StaffShareMode;
  /** settings.sharing, and calls.transcripts to turn on; audited as tenant.staff_transcripts_changed. */
  staff_transcripts?: boolean;
  dial_out_enabled?: boolean;
  allow_live_transfer?: boolean;
  return_calls_enabled?: boolean;
  return_calls_window_hours?: ReturnCallWindowHours;
  /** Staff can bring others into a live call (#57), and the most people one holds (3 to 10). */
  meetings_enabled?: boolean;
  meetings_max_people?: number;
  /** The longest Keeva takes notes in a meeting, in minutes (10 to 60). */
  meetings_notes_minutes?: number;
  /** Call recording (#32): on or off, how long recordings are kept (30/90/180/365 days; null until deleted), the
   * departments that are never recorded, and whether backups include the recordings. */
  call_recording_enabled?: boolean;
  call_recording_keep_days?: 30 | 90 | 180 | 365 | null;
  call_recording_excluded_departments?: string[];
  call_recording_in_backups?: boolean;
  frustration_detection?: boolean;
  frustration_action?: FrustrationAction;
  /** A caller pressing 0 reaches the fallback extension (off by default). */
  press_zero_enabled?: boolean;
  after_hours_press_zero_department?: string | null;
  /** "^[0-9]{0,4}$"; "" for none. */
  outside_line_prefix?: string;
  /** Replaces the saved choice; null: back to the hold tone. */
  waiting_audio?: WaitingAudioSetting | null;
  /** Super admins only; null clears. */
  asterisk_trunk?: string | null;
  asterisk_context?: string | null;
};

/** What Clear history erased, by kind (backend/schemas/tenant.py ErasedCounts). */
export interface ErasedCounts {
  /** Call records with their transcripts, messages to return included. */
  calls: number;
  /** "Couldn't answer" questions. */
  questions: number;
  /** Hourly usage figures. */
  usage_hours: number;
  test_calls: number;
  /** Unsaved call records the phone service was waiting to send again. */
  dead_letters: number;
  /** Saved report templates that save a caller number. */
  report_templates: number;
  /** Background report downloads, with their files. */
  report_downloads: number;
}

/** POST /api/tenants/{id}/clear-history. */
export interface HistoryCleared {
  erased: ErasedCounts;
}

/** GET /api/tenants/{id}/ai-notice: what callers hear first. */
export interface AiNotice {
  /** Whether the notice plays at all. */
  enabled?: boolean;
  /** The words as callers would hear them, enabled or not. */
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
  id: number;
  /** "page 3" for a document; the page's address for a link. */
  locator: string;
  title: string | null;
  /** "read", "failed" or "skipped". */
  status: string;
  reason: string | null;
  /** Set when the page looks built by JavaScript and little text was read from it. */
  warning: string | null;
  /** Whether View text has the page's text: false for a page read before View text existed. */
  has_text: boolean;
}

/** PageTextOut: GET /api/knowledge/sources/{id}/pages/{page_id}/text, what was read from one page. */
export interface KnowledgePageText {
  locator: string;
  title: string | null;
  /** null for a page read before View text existed: reading the link again fills it. */
  text: string | null;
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
  /** The passages the answer was given from, best first, each with where it came from. */
  sources: Array<{ title: string; locator: string; kind: "document" | "link" | "note"; text: string }>;
  found: boolean;
  ms: number;
}

/** GET /api/usage: one organisation's calls and minutes per month, newest first, this month included. */
export interface UsageMonth {
  /** "2026-10", on the organisation's clock. */
  month: string;
  calls: number;
  /** Each call rounded up to a whole minute. */
  minutes: number;
  /** Calls turned away by a blocklist (issue #35): never in calls or minutes. */
  blocked?: number;
}

export interface OrganisationUsage {
  months: UsageMonth[];
}

/** The AI cost rates in force for a month. */
export interface CostRate {
  per_minute: number;
  per_call: number;
}

/** One organisation's row in GET /api/system/usage (super admin). */
export interface UsageRow {
  tenant_id: number;
  name: string;
  calls: number;
  minutes: number;
  /** Null when no rates were in force that month. */
  estimated_cost: number | null;
}

/** GET /api/system/usage?month=YYYY-MM (super admin). */
export interface PlatformUsage {
  month: string;
  currency: string;
  rate: CostRate | null;
  rows: UsageRow[];
  totals: { calls: number; minutes: number; estimated_cost: number | null };
}

/** GET/PUT /api/system/ai-cost-rates: each period applies from its month until the next one starts. */
export interface CostRates {
  currency: string;
  periods: Array<CostRate & { from_month: string }>;
}

export interface CostRatesUpdate extends CostRate {
  currency: string;
}

/** GET /api/tenants/{id}/setup: what an organisation still has to do before real calls. */
export interface SetupItem {
  key: string;
  label: string;
  done: boolean;
  required: boolean;
  /** Where it's done, e.g. "/settings/phone-system#pbx". */
  link: string;
  /** Why it isn't done, when there's more to say ("The last connection test failed."). */
  detail: string | null;
}

export interface Setup {
  items: SetupItem[];
  required_done: number;
  required_total: number;
}

export type TestCallStatus = "checking" | "ringing" | "answered" | "talking" | "finished" | "no_answer" | "failed";

/** TestCallOut: a test call from Setup, rung through the organisation's own line. */
export interface TestCall {
  id: number;
  status: TestCallStatus;
  /** The plain reason a test failed or wasn't answered. */
  detail: string | null;
  target: string;
  created_at: string;
  updated_at: string;
  /** The call's record in Call logs, once it has arrived. */
  call_log_id: number | null;
}

/** The last backup run, as GET /api/system/backups reports it. */
export interface BackupRun {
  /** When the run started (naive UTC). */
  at: string;
  ok: boolean;
  /** The encrypted archive's size; null when the run failed. */
  size_bytes: number | null;
  /** What happened, in plain words: "Saved 12.4 MB as …", or why it failed. */
  detail: string;
  /** The archive's file name and its sha256 (null when the run failed). */
  name?: string | null;
  sha256?: string | null;
  /** "nightly", "start-up", "requested" (Back up now), "update" or "command line". */
  trigger?: string | null;
  /** Back up now's choices, when it was one. */
  scope?: BackupScope | null;
  organisation?: { id: number; name: string } | null;
  destination?: BackupDestination | null;
  label?: string | null;
  keep?: boolean | null;
  by?: string | null;
  /** A backup made for download, while it's still there to download (for an hour, or until it's downloaded). */
  download?: { name: string; sha256: string; size_bytes: number; until: string } | null;
}

export type BackupScope = "everything" | "organisation";
export type BackupDestination = "location" | "download" | "both";
export type BackupPhase = "preparing" | "encrypting" | "saving";

/** The backup running now: its step and the size so far. */
export interface BackupProgress {
  phase: BackupPhase;
  bytes: number | null;
  started_at?: string;
  trigger?: string;
  scope?: BackupScope;
  organisation?: { id: number; name: string } | null;
  destination?: BackupDestination;
  label?: string | null;
  by?: string | null;
}

/** GET /api/system/backups (super admin). Where backups go, when and how many are kept: Settings → Backups. */
export interface BackupStatus {
  /** A location and the age key are set (in Settings → Backups, or .env). */
  configured: boolean;
  last: BackupRun | null;
  /** A backup running now (any kind), or null. */
  running?: BackupProgress | null;
  /** The next scheduled run (naive UTC); null when backups aren't set up. */
  next_run_at: string | null;
  /** How many copies are kept; null when they're kept by age (keep_days). */
  keep: number | null;
  keep_days?: number | null;
  /** How many copies are in the location now. */
  copies: number;
  /** Where backups go, in words ("the backup folder /srv/backups"). */
  location?: string | null;
  /** Copying the backups from the previous location to the new one. */
  copy?: BackupCopy | null;
}

export interface BackupCopy {
  state: "copying" | "done" | "failed";
  copied: number;
  total: number;
  detail: string | null;
}

/** IncidentOut: an outage the platform noticed, opened after two failed checks in a row, closed after two good ones. */
export interface Incident {
  id: number;
  /** "telephony", "asterisk", "gemini", "email", "backup" or "line:<tenant_id>". */
  key: string;
  tenant_id: number | null;
  tenant_name: string | null;
  /** The problem: "Telephony service isn't answering". */
  title: string;
  /** A closed one that stopped being watched starts "No longer watched: " and says why. */
  detail: string;
  opened_at: string;
  closed_at: string | null;
}

/** GET /api/system/incidents?days=30: everything open, and what closed in those days, newest first. */
export interface Incidents {
  open: Incident[];
  recent: Incident[];
}

/** POST /api/system/alerts/test: how many alerts went out (one per super admin it reached). */
export interface TestAlertResult {
  sent: number;
}

/** MemberOut (GET /api/tenants/{id}/members): one person in one organisation. Never names their other ones. */
export interface Member {
  user_id: number;
  tenant_id: number;
  email: string;
  full_name: string;
  phone: string | null;
  role: RoleKey;
  role_id: number;
  role_name: string;
  /** Owners and Admins: every capability, and the switches don't apply. */
  full_access: boolean;
  /** What they can do here now: their role's capabilities, less what their switches take away. */
  capabilities: Capability[];
  can_read_transcripts: boolean;
  can_export: boolean;
  /** null: every department. A name the organisation no longer has stays until someone changes it. */
  departments: string[] | null;
  /** Access added to their role for them alone: contacts.view, contacts.edit, contacts.delete, appointments.view, branding.manage, settings.staff, settings.sharing, guide.view, guide.ask. Sorted. */
  extra_caps: Capability[];
  /** Their own phone here, for Take call. */
  extension: string | null;
  /** Switched on in this organisation. */
  is_active: boolean;
  /** Their account is on (an operator can switch it off everywhere). */
  account_active: boolean;
  two_step_enabled: boolean;
  invite_status: "pending" | "failed" | null;
  /** They also belong to another organisation (which isn't named), so only they change their sign-in details. */
  shared_account: boolean;
  created_at: string;
  last_login_at: string | null;
  /** The signed-in person may change this member's role, access and status. */
  can_manage: boolean;
  /** ...and send their invite again. */
  can_resend: boolean;
  /** ...and their name, email, phone and password. */
  can_edit_account: boolean;
}

/** POST /api/tenants/{id}/members. Switches left out take the role's defaults. */
export interface MemberInvite {
  email: string;
  full_name: string;
  role_id: number;
  extension?: string | null;
  can_read_transcripts?: boolean;
  can_export?: boolean;
  departments?: string[] | null;
  extra_caps?: Capability[];
  phone?: string | null;
  /** Email them a link; false adds them now with `password` (or, for an operator, an existing account as it is). */
  invite: boolean;
  password?: string;
}

/** PUT /api/tenants/{id}/members/{user_id}: only what changed. departments null = every department. */
export interface MemberUpdate {
  role_id?: number;
  can_read_transcripts?: boolean;
  can_export?: boolean;
  departments?: string[] | null;
  extra_caps?: Capability[];
  /** null clears it. */
  extension?: string | null;
  is_active?: boolean;
}

/** RoleOut (GET /api/roles?tenant_id=): a built-in, or one the organisation made. */
export interface RoleDef {
  id: number;
  /** The built-ins' key; null for the organisation's own. */
  key: MemberRole | null;
  name: string;
  description: string;
  caps: Capability[];
  is_builtin: boolean;
  /** Owners and Admins: the switches don't apply. */
  full_access: boolean;
  /** People with it here, invites included. */
  member_count: number;
  /** A new person's switches with this role. */
  defaults: { can_read_transcripts: boolean; can_export: boolean };
  /** The signed-in person may give it: it holds nothing they don't. */
  can_assign: boolean;
  /** ...and change or delete it. */
  can_edit: boolean;
}

/** POST /api/roles; PATCH sends only what changed. */
export interface RoleInput {
  name: string;
  description: string;
  caps: Capability[];
}

/** GET /api/permissions: every capability a role can hold, grouped, each with what it allows. */
export interface PermissionGroup {
  label: string;
  permissions: Array<{ key: Capability; label: string; explanation: string }>;
}

/** GET /api/live-calls/options?tenant_id=: what this person may do with a call in progress there. */
export interface LiveCallOptions {
  allow_live_transfer: boolean;
  can_send_to_fallback: boolean;
  fallback_extension: string | null;
  can_take: boolean;
  /** Their own extension there; null when they haven't one. */
  extension: string | null;
  /** Meetings: this person may start one, the organisation has them on, and the most people one holds. */
  can_meet?: boolean;
  can_meet_outside?: boolean;
  meetings_enabled?: boolean;
  meeting_max_people?: number;
  /** Departments and people a call may be sent on to (empty when they may not, or the organisation has it off). */
  destinations: LiveCallDestination[];
}

/** GET /api/live-calls/meeting-choices: who can be added to a meeting. */
export interface MeetingChoices {
  staff: Array<{ name: string; department?: string | null }>;
  departments: Array<{ key: string; name: string }>;
  /** Outside numbers are allowed here (the Outside number choice shows only then). */
  outside: boolean;
}

/** GET /api/call-logs/hung-up: a caller who hung up early in the last hour and hasn't been rung back. */
export interface HungUpCall {
  id: number;
  tenant_id: number;
  caller_id: string;
  caller_line_type?: "mobile" | "landline" | "international" | "withheld" | null;
  caller_recognition?: "recognised" | "asked" | "matched" | "none" | null;
  caller_name: string | null;
  caller_company: string | null;
  started_at: string;
  duration_seconds: number;
}

export interface LiveCallDestination {
  name: string;
  extension: string;
  kind: "department" | "person";
}

/** GET /api/live-calls/context: what is known about each live caller, by call. Counts are null when the person may
 * not read the call log or the number is withheld. */
export interface LiveCallContext {
  contact_name: string | null;
  contact_company: string | null;
  calls_this_week: number | null;
  open_messages: number | null;
}

/** PUT /api/tenants/{id}/members/{user_id}/account: account stewards only. */
export interface MemberAccountUpdate {
  full_name?: string;
  email?: string;
  phone?: string | null;
  password?: string;
}
