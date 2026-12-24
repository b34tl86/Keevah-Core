// Form model for the Reception settings page: values, validation (mirrors
// backend/schemas/tenant.py + common.py), the PUT payload and server-error mapping.
import type { Path } from "react-hook-form";
import { z } from "zod";
import type { FieldErrors } from "@/lib/errors";
import { possessive } from "@/lib/wording";
import { can, type Capability } from "@/lib/capabilities";
import type {
  DepartmentOptions,
  Me,
  SendNotes,
  StaffMember,
  Tenant,
  TenantUpdate,
  WaitingAudioSetting,
  WaitingChoice,
  WaitingSource,
} from "@/types/api";

export const PROMPT_MAX = 20_000;
export const MAX_DEPARTMENTS = 50;
export const MAX_STAFF = 200;
export const STAFF_NAME_MAX = 50;
// Same ids as backend/voice_catalog.py.
export const SUPPORTED_VOICES = [
  "Aoede", "Kore", "Leda", "Sulafat", "Despina", "Charon", "Fenrir", "Puck", "Achird", "Algieba", "Daro", "Hali", "Fola",
] as const;
export type SupportedVoice = (typeof SUPPORTED_VOICES)[number];

// Same patterns as backend/schemas/common.py.
const HOSTNAME_RE = /^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$/;
const SUBDOMAIN_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const EXTENSION_RE = /^[0-9]{1,15}$/;
const DEPARTMENT_RE = /^[a-z][a-z0-9_]{0,49}$/;

/**
 * Every card of the organisation's settings, the page it is on (pages.ts), and the capability that changes it, as
 * backend/permissions.py TENANT_FIELD_CAPS maps its fields. The organisation card is read-only except for operators;
 * it shows with the phone system.
 */
export const SECTIONS = [
  { id: "receptionist", label: "Voice and greeting", page: "receptionist", cap: "settings.reception" },
  { id: "meetings", label: "Meetings", page: "receptionist", cap: "settings.reception" },
  { id: "call-recording", label: "Call recording", page: "receptionist", cap: "recordings.manage" },
  { id: "notice", label: "AI notice", page: "ai-notice", cap: "settings.ai_notice" },
  { id: "waiting-audio", label: "Waiting audio", page: "waiting-audio", cap: "settings.reception" },
  { id: "hours", label: "Opening hours", page: "hours", cap: "settings.hours" },
  { id: "call-handling", label: "Call timing", page: "call-timing", cap: "settings.reception" },
  { id: "return-calls", label: "Return calls", page: "call-timing", cap: "settings.reception" },
  { id: "departments", label: "Departments", page: "departments", cap: "settings.departments" },
  { id: "fallback", label: "Fallback extension", page: "departments", cap: "settings.departments" },
  // What each department's callers hear while they wait: the waiting audio's capability, not the departments'.
  { id: "department-waiting", label: "Waiting audio by department", page: "departments", cap: "settings.reception" },
  { id: "staff", label: "Staff directory", page: "staff", cap: "settings.staff" },
  { id: "staff-sharing", label: "Who calls can be emailed to", page: "staff", cap: "settings.sharing" },
  { id: "staff-recognition", label: "Staff recognition", page: "staff", cap: "settings.departments" },
  { id: "dial-out", label: "Dialling out", page: "dial-out", cap: "dial_out.manage" },
  { id: "notifications", label: "Email summaries", page: "email", cap: "settings.reception" },
  { id: "report-attachments", label: "Report attachments", page: "email", cap: "settings.reception" },
  { id: "retention", label: "Data retention", page: "retention", cap: "settings.reception" },
  { id: "organisation", label: "Organisation", page: "phone-system", cap: "settings.reception" },
  { id: "pbx", label: "PBX connection", page: "phone-system", cap: "settings.reception" },
] as const satisfies readonly { id: string; label: string; page: string; cap: Capability }[];

/** The Staff page's own permissions, each of which opens its card without settings.view (the API reads the organisation
 * for them too, without the rest of it): the staff list, and who on it a call can be emailed to. */
const WITHOUT_VIEW = new Set<Capability>(["settings.staff", "settings.sharing"]);

/** An Owner or Admin of the organisation (the server's full_access); operators are checked before this. */
const fullAccess = (me: Me) => me.active?.role === "owner" || me.active?.role === "admin";

/** Is the card this person's to use? Operators use every one. */
export function canUseSection(me: Me, id: SectionId): boolean {
  if (me.is_super_admin) return true;
  const cap = SECTIONS.find((s) => s.id === id)?.cap;
  if (id === "report-attachments" && !fullAccess(me)) return false; // as the server: Owner or Admin only
  return !!cap && (can(me, "settings.view") || WITHOUT_VIEW.has(cap)) && can(me, cap);
}

/** The cards this person can use, in page order. */
export function visibleSections(me: Me): (typeof SECTIONS)[number][] {
  return SECTIONS.filter((s) => canUseSection(me, s.id));
}
export type SectionId = (typeof SECTIONS)[number]["id"];
export type FormPageId = (typeof SECTIONS)[number]["page"];

/** The section each form field is in, so an error on a field that's on another page can say where it is. */
export const FIELD_SECTIONS: Record<string, SectionId> = {
  name: "organisation",
  subdomain: "organisation",
  is_active: "organisation",
  show_server_status: "organisation",
  appointments_enabled: "organisation",
  branding_allowed: "organisation",
  pbx_host: "pbx",
  pbx_port: "pbx",
  ami_username: "pbx",
  ami_password: "pbx",
  sip_extension: "pbx",
  sip_password: "pbx",
  asterisk_trunk: "pbx",
  asterisk_context: "pbx",
  ai_persona_prompt: "receptionist",
  receptionist_name: "receptionist",
  ai_voice: "receptionist",
  noise_reduction: "receptionist",
  english_summaries: "receptionist",
  frustration_detection: "receptionist",
  frustration_action: "receptionist",
  ai_notice_template: "notice",
  ai_notice_enabled: "notice",
  ai_fallback_extension: "fallback",
  press_zero_enabled: "fallback",
  after_hours_press_zero_department: "fallback",
  allow_live_transfer: "fallback",
  ring_seconds: "call-handling",
  max_call_minutes: "call-handling",
  silence_prompt_seconds: "call-handling",
  silence_hangup_seconds: "call-handling",
  wait_amber_seconds: "call-handling",
  wait_red_seconds: "call-handling",
  dial_out_enabled: "dial-out",
  outside_line_prefix: "dial-out",
  return_calls_enabled: "return-calls",
  return_calls_window_hours: "return-calls",
  meetings_enabled: "meetings",
  meetings_max_people: "meetings",
  meetings_notes_minutes: "meetings",
  call_recording_enabled: "call-recording",
  call_recording_keep_days: "call-recording",
  call_recording_excluded_departments: "call-recording",
  call_recording_in_backups: "call-recording",
  notification_email: "notifications",
  email_trigger: "notifications",
  email_include_transcript: "notifications",
  report_attachment_domains: "report-attachments",
  departments: "departments",
  staff: "staff",
  staff_share_mode: "staff-sharing",
  staff_transcripts: "staff-sharing",
  staff_extension_length: "staff-recognition",
  staff_strip_prefixes: "staff-recognition",
  staff_match_caller_name: "staff-recognition",
  time_zone: "hours",
  hours: "hours",
  hours_enabled: "hours",
  retention_days: "retention",
  activity_view_days: "retention",
  waiting_source: "waiting-audio",
  waiting_track: "waiting-audio",
  waiting_file: "waiting-audio",
  waiting_messages: "waiting-audio",
  waiting_every: "waiting-audio",
  waiting_departments: "department-waiting",
};

/** "departments.2.extension" -> the page that field is on, or null when it isn't a known field. */
export function pageOfField(path: string): FormPageId | null {
  const section = FIELD_SECTIONS[path.split(".")[0] ?? ""];
  return section ? (SECTIONS.find((s) => s.id === section)?.page ?? null) : null;
}

/** The fields "Test saved connection" depends on. */
export const PBX_FIELDS = ["pbx_host", "pbx_port", "ami_username", "ami_password"] as const;

// ---- The AI notice: same rules and words as backend/services/ai_notice.py.
export const NOTICE_MAX = 240;
/** A wording's {receptionist_name} is measured at the longest name allowed, so a later name can't push it over. */
export const NOTICE_NAME_LENGTH = 40;
export const DEFAULT_NOTICE_TEMPLATE =
  "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call is transcribed.";
// As the server's ai_notice._FILL: a "'s" after a placeholder (either case of the s; ' \u2019 \u2018 \u02bc \u00b4 or `)
// takes the possessive rule, and the other placeholders are filled in plain.
const NOTICE_PLACEHOLDER =
  /\{(organisation|receptionist_name)\}['\u2019\u2018\u02bc\u00b4`][sS]\b|\{(receptionist_name|organisation)\}/g;
/** Why the API refuses a wording (a 422 whose detail is one of these goes under the field). */
const NOTICE_PROBLEMS = new Set([
  "The notice must fit on one line.",
  "The notice can be up to 240 characters.",
  "Only {receptionist_name} and {organisation} can be filled in.",
  "The notice must say the caller is speaking with an AI.",
  "The notice must say the call is transcribed or recorded.",
]);
export const isNoticeProblem = (message: string) => NOTICE_PROBLEMS.has(message);
/** Why the API won't switch recording on or keep it on (backend/services/call_recording.py): shown by the switch. */
const RECORDING_PROBLEMS = new Set([
  "Add that the call is recorded to the AI notice first.",
  "This server can't record calls yet: install ffmpeg.",
]);
/** Also each "Turn off call recording …" refusal: the change would leave callers without a notice that says so. */
export const isRecordingProblem = (message: string) =>
  RECORDING_PROBLEMS.has(message) || message.startsWith("Turn off call recording ");
export const usesReceptionistName = (template: string) => template.includes("{receptionist_name}");

/** The notice's length as the API checks it: names filled in, spaces collapsed, in characters. */
export function noticeLength(template: string, organisation: string): number {
  const value = (key: string) => (key === "organisation" ? organisation : "x".repeat(NOTICE_NAME_LENGTH));
  const filled = template.replace(NOTICE_PLACEHOLDER, (_, possessiveKey?: string, plainKey?: string) =>
    possessiveKey ? possessive(value(possessiveKey)) : value(plainKey!),
  );
  return charCount(filled.split(/\s+/).filter(Boolean).join(" "));
}

// ---- Phone wiring on Keevah's Asterisk (super admins): same pattern as backend/schemas/tenant.py WiringName.
export const WIRING_FIELDS = ["asterisk_trunk", "asterisk_context"] as const;
type WiringField = (typeof WIRING_FIELDS)[number];
const WIRING_RE = /^[A-Za-z0-9_.-]{1,64}$/;
const SIP_PASSWORD_RE = /^[!-:<-~]{1,128}$/;
const WIRING_MESSAGE = "Use letters, digits, full stops, hyphens and underscores only (up to 64).";
const WIRING_CLASHES: Record<string, WiringField | "pbx_host"> = {
  "Another organisation's PBX already has this address.": "pbx_host",
  "Another organisation already uses this trunk.": "asterisk_trunk",
  "Another organisation already uses this route.": "asterisk_context",
};
/** Which wiring field a 409 is about, or null for another conflict (the subdomain). */
export const wiringClashField = (message: string): WiringField | "pbx_host" | null => WIRING_CLASHES[message] ?? null;

/** The names the operator's convention gives a subdomain (acme -> acme-pbx, from-acme); "" when too long. */
export function suggestedWiring(subdomain: string): Record<WiringField, string> {
  const fit = (name: string) => (WIRING_RE.test(name) ? name : "");
  return { asterisk_trunk: fit(`${subdomain}-pbx`), asterisk_context: fit(`from-${subdomain}`) };
}

const numberFormat = new Intl.NumberFormat("en-GB");
export const formatCount = (n: number) => numberFormat.format(n);

/** Characters as the backend counts them (Python len(): code points, not UTF-16 units). */
export const charCount = (value: string) => Array.from(value).length;

export const DAYS = [
  ["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"],
  ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"],
] as const;
export type Day = (typeof DAYS)[number][0];
export type DayHours = { open: boolean; from: string; to: string };
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;
const dayHoursSchema = z.object({ open: z.boolean(), from: z.string(), to: z.string() });

/** Every IANA zone the browser knows, UTC first, plus the saved one if it's missing from the list. */
export function timeZones(saved?: string): string[] {
  const zones = new Set(["UTC", ...Intl.supportedValuesOf("timeZone")]);
  if (saved) zones.add(saved);
  return [...zones];
}

/** One period per day in the form; saved data with a lunch break shows as first opening to last closing. */
function dayHours(periods: string[][] | undefined, fallbackOpen: boolean): DayHours {
  if (!periods) return { open: fallbackOpen, from: "09:00", to: "18:00" };
  return { open: periods.length > 0, from: periods[0]?.[0] ?? "09:00", to: periods.at(-1)?.[1] ?? "18:00" };
}

/** Retention periods offered in settings, in days. The API takes any whole number from 7 to 3650. */
export const RETENTION_PERIODS: ReadonlyArray<readonly [number, string]> = [
  [30, "30 days"],
  [90, "90 days"],
  [180, "6 months"],
  [365, "1 year"],
  [730, "2 years"],
  [2555, "7 years"],
];
export const retentionLabel = (days: number) => RETENTION_PERIODS.find(([d]) => d === days)?.[1] ?? `${days} days`;

/** The periods to offer: the presets, plus a saved period that was set some other way. */
export function retentionChoices(saved: number | null | undefined): number[] {
  const days = RETENTION_PERIODS.map(([d]) => d);
  return saved && !days.includes(saved) ? [...days, saved].sort((a, b) => a - b) : days;
}

/** How long records of who opened calls are kept, in days; backend/schemas/tenant.py ActivityViewDays takes just these. */
export const ACTIVITY_VIEW_PERIODS: ReadonlyArray<readonly [number, string]> = [
  [30, "30 days"],
  [90, "90 days"],
  [180, "6 months"],
  [365, "1 year"],
];

export const RECEPTIONIST_NAME_MAX = 40;

// ---- Waiting audio: same rules as backend/schemas/waiting_audio.py.
/** The built-in tracks, as backend telephony/hold_music.py TRACKS names them: generated by Keevah, nothing to license. */
export const WAITING_TRACKS = [
  { id: "calm-piano", name: "Calm piano" },
  { id: "soft-acoustic", name: "Soft acoustic" },
  { id: "light-corporate", name: "Light corporate" },
  { id: "ambient", name: "Ambient" },
] as const;
export const WAITING_MESSAGE_MAX = 200;
export const MAX_WAITING_MESSAGES = 5;
export const WAITING_EVERY = [15, 300] as const;
export type WaitingSourceValue = WaitingSource;
/** One message in the form: typed words, or a recording (an upload's id, "" until one is chosen). */
export type WaitingMessageRow = { kind: "text" | "recording"; text: string; file: string };
/** A department's own waiting audio in the form: "" (the organisation's), "tone", "silence", "music:<track>" or
 * "custom:<upload id>"; and whether the organisation's messages play between it. */
export type DepartmentWaitingValue = { audio: string; messages: boolean };

const waitingMessageRows = z
  .array(z.object({ kind: z.enum(["text", "recording"]), text: z.string(), file: z.string() }))
  .superRefine((rows, ctx) => {
    rows.forEach((row, i) => {
      if (row.kind === "recording") {
        if (!row.file) ctx.addIssue({ code: "custom", path: [i, "file"], message: "Choose a recording, or remove it." });
        return;
      }
      const text = row.text.trim();
      if (!text) ctx.addIssue({ code: "custom", path: [i, "text"], message: "Type the message, or remove it." });
      else if (/[\n\r]/.test(row.text)) ctx.addIssue({ code: "custom", path: [i, "text"], message: "A message must fit on one line." });
      else if (charCount(text) > WAITING_MESSAGE_MAX) {
        ctx.addIssue({ code: "custom", path: [i, "text"], message: `Use up to ${WAITING_MESSAGE_MAX} characters.` });
      }
    });
    if (rows.length > MAX_WAITING_MESSAGES) ctx.addIssue({ code: "custom", message: `Up to ${MAX_WAITING_MESSAGES} messages.` });
  });

/** A department's audio as the form holds it. */
export function departmentAudioValue(choice: WaitingChoice | undefined): string {
  if (!choice) return "";
  if (choice.source === "music") return `music:${choice.track ?? ""}`;
  if (choice.source === "custom") return `custom:${choice.file_id ?? ""}`;
  return choice.source;
}

/** The form's "music:calm-piano" (and the rest) as the API's choice. */
export function departmentAudioChoice(value: string): WaitingChoice {
  const [source, rest = ""] = value.split(":");
  if (source === "music") return { source: "music", track: rest, file_id: null };
  if (source === "custom") return { source: "custom", track: null, file_id: Number(rest) };
  return { source: source === "silence" ? "silence" : "tone", track: null, file_id: null };
}

function waitingValues(setting: WaitingAudioSetting | null | undefined) {
  const chosen = setting?.default;
  return {
    waiting_source: chosen?.source ?? "tone",
    waiting_track: chosen?.track ?? WAITING_TRACKS[0].id,
    waiting_file: chosen?.file_id != null ? String(chosen.file_id) : "",
    waiting_messages: (chosen?.messages ?? []).map(
      (m): WaitingMessageRow =>
        m.file_id != null ? { kind: "recording", text: "", file: String(m.file_id) } : { kind: "text", text: m.text ?? "", file: "" },
    ),
    waiting_every: String(chosen?.message_every ?? 45),
    waiting_departments: Object.fromEntries(
      Object.entries(setting?.departments ?? {}).map(([name, d]): [string, DepartmentWaitingValue] => [
        name,
        { audio: departmentAudioValue(d), messages: d.messages },
      ]),
    ),
  };
}

/** The setting to save: what doesn't apply to the choice left out, and only departments that are being saved. */
export function waitingSetting(values: SettingsValues): WaitingAudioSetting {
  const source = values.waiting_source;
  const names = new Set(Object.keys(departmentsDict(values.departments)));
  const departments: WaitingAudioSetting["departments"] = {};
  for (const [name, own] of Object.entries(values.waiting_departments)) {
    if (names.has(name) && own.audio) departments[name] = { ...departmentAudioChoice(own.audio), messages: own.messages };
  }
  return {
    default: {
      source,
      track: source === "music" ? values.waiting_track : null,
      file_id: source === "custom" && values.waiting_file ? Number(values.waiting_file) : null,
      messages: values.waiting_messages.map((m) =>
        m.kind === "recording" ? { file_id: Number(m.file) } : { text: m.text.trim().replace(/\s+/g, " ") },
      ),
      message_every: Number(values.waiting_every),
    },
    departments,
  };
}

/** Call handling, in the API's own bounds: [field, min, max]. */
export const CALL_HANDLING = [
  ["ring_seconds", 10, 120],
  ["max_call_minutes", 2, 120],
  ["silence_prompt_seconds", 5, 120],
  ["silence_hangup_seconds", 10, 300],
  ["wait_amber_seconds", 5, 600],
  ["wait_red_seconds", 10, 1200],
] as const;
const wholeIn = (min: number, max: number) =>
  z
    .string()
    .trim()
    .refine((v) => /^\d{1,4}$/.test(v) && Number(v) >= min && Number(v) <= max, `Enter a whole number from ${min} to ${max}.`);
/** Same rule and words as backend TenantUpdate.outside_line_prefix. */
const PREFIX_RE = /^[0-9]{0,4}$/;
export const PREFIX_MESSAGE = "Use up to 4 digits, or leave it empty.";
const PLAIN_NAME = /^\p{L}[\p{L}\p{M} .'-]*$/u;
/** Mirrors backend/schemas/tenant.py receptionist_name(): the name goes into the AI's instructions. */
export const tidyName = (value: string) => value.trim().replace(/\s+/g, " ");
export const isPlainName = (value: string) =>
  !/[\n\r\t]/.test(value) &&
  (tidyName(value) === "" || (charCount(tidyName(value)) <= RECEPTIONIST_NAME_MAX && PLAIN_NAME.test(tidyName(value))));

/** Mirrors backend staff names: a letter first, then letters (any script), marks, spaces and . ' - only. */
export const isStaffName = (tidy: string) => PLAIN_NAME.test(tidy);

/** "  Sales Team " -> "sales_team". */
export function normaliseDepartmentName(value: string): string {
  return value.trim().toLowerCase().replace(/\s+/g, "_");
}

/** One department in the form: its name and extension, and how it takes a transfer. Call notes are set per person
 * in the staff directory (#74). */
export type DepartmentRow = {
  name: string;
  extension: string;
  transfer: DepartmentOptions["transfer"];
  ring: "department" | "fallback";
  hours_mode: "office" | "always" | "custom";
  after_hours_reasons: string;
  backup_number: string;
};
type DepartmentField = keyof DepartmentRow;
/** In page order: the fields of one department row. */
const ROW_FIELDS = ["name", "extension", "ring", "transfer", "hours_mode", "after_hours_reasons", "backup_number"] as const satisfies DepartmentField[];
const OPTION_FIELDS = new Set<string>(["ring", "transfer", "hours_mode", "after_hours_reasons", "backup_number"]);

/** A department with no options saved takes a warm transfer and rings its own extension (as the API). */
export function departmentRow(name = "", extension = "", options?: DepartmentOptions): DepartmentRow {
  return {
    name,
    extension,
    transfer: options?.transfer ?? "warm",
    ring: options?.ring ?? "department",
    hours_mode: options?.hours_mode ?? "office",
    after_hours_reasons: options?.after_hours_reasons ?? "",
    backup_number: options?.backup_number ?? "",
  };
}

export const isBlankRow = (row: DepartmentRow) => !row.name.trim() && !row.extension.trim();

/** One person in the form (department "" for none). send_notes: their call notes (#74). */
export type StaffRow = { name: string; extension: string; department: string; email: string; send_notes: SendNotes };
type StaffField = keyof StaffRow;
const STAFF_FIELDS = ["name", "extension", "department", "email", "send_notes"] as const satisfies StaffField[];

export const staffRow = (name = "", extension = "", department = "", email = "", send_notes: SendNotes = "never"): StaffRow => ({
  name,
  extension,
  department,
  email,
  send_notes,
});

/** What Send notes says, in the form and in the CSV file. */
export const SEND_NOTES_LABELS: Record<SendNotes, string> = {
  never: "Never",
  always: "Always",
  ask: "Ask them",
};
export const NOTES_NEED_EMAIL = "Add an email to send them call notes.";

/** The longest email address the API takes (backend/schemas/tenant.py). */
export const STAFF_EMAIL_MAX = 254;
/** An address as the duplicate check compares it: trimmed, in any case. */
export const staffEmailKey = (email: string) => email.trim().toLowerCase();

/** A row with no name and no extension is ignored on save, whatever department it has. */
export const isBlankStaffRow = (row: StaffRow) => !row.name.trim() && !row.extension.trim();

/** A name as the duplicate check compares it: tidied, in any case. */
export const staffKey = (name: string) => tidyName(name).toLowerCase();

const staffRows = z
  .array(z.object({
    name: z.string(), extension: z.string(), department: z.string(), email: z.string(),
    send_notes: z.enum(["never", "always", "ask"]),
  }))
  .superRefine((rows, ctx) => {
  const seen = new Set<string>();
  const emails = new Map<string, string>(); // address (any case) -> the first person using it
  let filled = 0;
  rows.forEach((row, i) => {
    if (isBlankStaffRow(row)) return;
    filled += 1;
    const name = tidyName(row.name);
    const extension = row.extension.trim();
    if (!name) {
      ctx.addIssue({ code: "custom", path: [i, "name"], message: "Enter the person's name." });
    } else if (!isStaffName(name)) {
      ctx.addIssue({ code: "custom", path: [i, "name"], message: "Use letters for the name." });
    } else if (charCount(name) > STAFF_NAME_MAX) {
      ctx.addIssue({ code: "custom", path: [i, "name"], message: `Use up to ${STAFF_NAME_MAX} characters.` });
    } else if (seen.has(staffKey(name))) {
      ctx.addIssue({ code: "custom", path: [i, "name"], message: `There's already someone called ${name}.` });
    }
    if (name) seen.add(staffKey(name));
    if (!extension) {
      ctx.addIssue({ code: "custom", path: [i, "extension"], message: "Enter an extension." });
    } else if (!EXTENSION_RE.test(extension)) {
      ctx.addIssue({ code: "custom", path: [i, "extension"], message: "Use digits only, up to 15." });
    }
    const email = row.email.trim();
    if (email) {
      const other = emails.get(staffEmailKey(email));
      if (charCount(email) > STAFF_EMAIL_MAX) {
        ctx.addIssue({ code: "custom", path: [i, "email"], message: `Use up to ${STAFF_EMAIL_MAX} characters.` });
      } else if (!z.string().email().safeParse(email).success) {
        ctx.addIssue({ code: "custom", path: [i, "email"], message: "Enter a valid email address." });
      } else if (other !== undefined) {
        ctx.addIssue({ code: "custom", path: [i, "email"], message: `${email} is already used by ${other}.` });
      } else {
        emails.set(staffEmailKey(email), name || "someone else");
      }
    } else if (row.send_notes !== "never") {
      ctx.addIssue({ code: "custom", path: [i, "email"], message: NOTES_NEED_EMAIL });
    }
  });
  if (filled > MAX_STAFF) ctx.addIssue({ code: "custom", message: `Up to ${MAX_STAFF} people.` });
});

// ---- Staff recognition (issue #28): same bounds as backend/schemas/tenant.py StaffExtensionLength, StaffPrefixes.
export const EXTENSION_LENGTH_MIN = 2;
export const EXTENSION_LENGTH_MAX = 10;
export const MAX_PREFIXES = 10;
export const EXTENSION_LENGTH_MESSAGE = `Enter a whole number from ${EXTENSION_LENGTH_MIN} to ${EXTENSION_LENGTH_MAX}, or leave it empty.`;
export const PREFIXES_MESSAGE = "Use digits only, up to 15 in each, with a comma between them.";

/** "+971 4 234, 9" -> ["9714234", "9"]: spaces, dashes, dots, brackets and + dropped; blanks and repeats left out. */
export function parsePrefixes(text: string): string[] {
  const items = text.split(/[,;\n]/).map((item) => item.replace(/[\s\-+().]/g, "")).filter(Boolean);
  return [...new Set(items)];
}

export const DOMAINS_MESSAGE = "Enter domains like example.com, one per line.";
const MAX_DOMAINS = 20;
/** One domain a line, as typed: the server lower-cases them, drops a leading @ and repeats. */
export function parseDomains(text: string): string[] {
  return text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}
// The server's rule (backend/schemas/tenant.py DOMAIN_RE), after the same tidying.
const DOMAIN_RE = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;
const domainsValid = (text: string) =>
  parseDomains(text).every((d) => DOMAIN_RE.test(d.replace(/^@/, "").toLowerCase()));

const prefixesValid = (text: string) => parsePrefixes(text).every((p) => /^[0-9]{1,15}$/.test(p));

/** A plain-words warning about the staff list's extensions: they still save, but some calls won't be recognised. */
export interface StaffWarning {
  kind: "missing" | "format" | "length" | "shared";
  message: string;
  /** The rows (positions in the list given) the warning is about. */
  rows: number[];
}

const namesList = (names: string[]) =>
  names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/**
 * Extensions that keep someone from being recognised when they call in: none, not digits only, not the extension
 * length set under Staff recognition, or shared (the receptionist then asks which of them is calling).
 */
export function staffWarnings(rows: StaffRow[], extensionLength: string): StaffWarning[] {
  const length = /^\d{1,2}$/.test(extensionLength.trim()) ? Number(extensionLength.trim()) : null;
  const warnings: StaffWarning[] = [];
  const byExtension = new Map<string, Array<{ name: string; index: number }>>();
  for (const [index, row] of rows.entries()) {
    if (isBlankStaffRow(row)) continue;
    const name = tidyName(row.name) || "Someone without a name";
    const extension = row.extension.trim();
    if (!extension) {
      warnings.push({ kind: "missing", message: `${name} has no extension, so they can't be recognised when they call in.`, rows: [index] });
      continue;
    }
    if (!EXTENSION_RE.test(extension)) {
      warnings.push({ kind: "format", message: `${name}'s extension ${extension} isn't digits only.`, rows: [index] });
      continue;
    }
    if (length && extension.length !== length) {
      warnings.push({
        kind: "length",
        message: `${name}'s extension ${extension} isn't ${length} digits, the extension length under Staff recognition.`,
        rows: [index],
      });
    }
    byExtension.set(extension, [...(byExtension.get(extension) ?? []), { name, index }]);
  }
  for (const [extension, people] of byExtension) {
    if (people.length > 1) {
      warnings.push({
        kind: "shared",
        message: `${namesList(people.map((p) => p.name))} share extension ${extension}, so the receptionist asks which of them is calling.`,
        rows: people.map((p) => p.index),
      });
    }
  }
  return warnings;
}

const isPort = (value: string) => /^\d{1,5}$/.test(value) && Number(value) >= 1 && Number(value) <= 65535;

const departmentRows = z
  .array(
    z.object({
      name: z.string(),
      extension: z.string(),
      transfer: z.enum(["cold", "warm"]),
      ring: z.enum(["department", "fallback"]),
      hours_mode: z.enum(["office", "always", "custom"]),
      after_hours_reasons: z.string().max(200),
      backup_number: z.string().max(32),
    }),
  )
  .superRefine((rows, ctx) => {
    const seen = new Set<string>();
    let filled = 0;
    rows.forEach((row, i) => {
      if (isBlankRow(row)) return; // ignored on save
      filled += 1;
      const name = normaliseDepartmentName(row.name);
      const extension = row.extension.trim();
      if (!name) {
        ctx.addIssue({ code: "custom", path: [i, "name"], message: "Enter a department name." });
      } else if (!DEPARTMENT_RE.test(name)) {
        ctx.addIssue({
          code: "custom",
          path: [i, "name"],
          message: "Start with a letter, then use only a–z, 0–9 and _ (up to 50 characters).",
        });
      } else if (seen.has(name)) {
        ctx.addIssue({ code: "custom", path: [i, "name"], message: `"${name}" is already in the list. Use each name once.` });
      }
      if (name) seen.add(name);
      if (!extension) {
        ctx.addIssue({ code: "custom", path: [i, "extension"], message: "Enter an extension." });
      } else if (!EXTENSION_RE.test(extension)) {
        ctx.addIssue({ code: "custom", path: [i, "extension"], message: "Use digits only, up to 15." });
      }
    });
    if (filled > MAX_DEPARTMENTS) {
      ctx.addIssue({ code: "custom", message: `You can add up to ${MAX_DEPARTMENTS} departments.` });
    }
  });

/** Admins can't edit name/subdomain, so those are only validated for super admins. */
export function makeSchema(isSuper: boolean) {
  const name = isSuper
    ? z.string().trim().min(1, "Enter the organisation name.").max(200, "Keep the name to 200 characters or fewer.")
    : z.string();
  const subdomain = isSuper
    ? z
        .string()
        .trim()
        .min(1, "Enter a subdomain.")
        .max(63, "Keep the subdomain to 63 characters or fewer.")
        .regex(SUBDOMAIN_RE, "Use lowercase letters, digits and hyphens, starting and ending with a letter or digit.")
    : z.string();
  // Blank is "not wired yet".
  const wiring = isSuper ? z.string().trim().refine((v) => !v || WIRING_RE.test(v), WIRING_MESSAGE) : z.string();
  const sipExtension = isSuper
    ? z.string().trim().refine((v) => !v || /^[0-9]{1,15}$/.test(v), "Use digits only, like 8000.")
    : z.string();
  // It goes into Asterisk's pjsip.conf, where ";" starts a comment and a space would end it. Blank keeps the saved one.
  const sipPassword = isSuper
    ? z.string().refine((v) => !v || SIP_PASSWORD_RE.test(v), "Use up to 128 characters without spaces or semicolons (;).")
    : z.string();

  return z.object({
    name,
    subdomain,
    is_active: z.boolean(),
    show_server_status: z.boolean(),
    appointments_enabled: z.boolean(),
    branding_allowed: z.boolean(),
    pbx_host: z
      .string()
      .trim()
      .min(1, "Enter the PBX host name or IP address.")
      .max(255, "Keep the host to 255 characters or fewer.")
      .regex(HOSTNAME_RE, "Enter a host name or IP address, such as 192.168.1.10 or pbx.example.com."),
    pbx_port: z.string().trim().min(1, "Enter the AMI port.").refine(isPort, "Enter a port from 1 to 65535."),
    ami_username: z
      .string()
      .trim()
      .min(1, "Enter the AMI username.")
      .max(100, "Keep the username to 100 characters or fewer."),
    ami_password: z.string().max(256, "Keep the password to 256 characters or fewer."),
    ai_persona_prompt: z
      .string()
      .refine((v) => v.trim().length > 0, "Describe how the receptionist should answer calls.")
      .refine(
        (v) => charCount(v) <= PROMPT_MAX,
        `Shorten the instructions to ${formatCount(PROMPT_MAX)} characters or fewer.`,
      ),
    ai_voice: z.enum(SUPPORTED_VOICES),
    ai_notice_template: z.string(), // its rules need the organisation, so the API checks them, in its own words
    ai_notice_enabled: z.boolean(),
    email_include_transcript: z.boolean(),
    report_attachment_domains: z
      .string()
      .refine(domainsValid, DOMAINS_MESSAGE)
      .refine((v) => parseDomains(v).length <= MAX_DOMAINS, `Up to ${MAX_DOMAINS} domains.`),
    asterisk_trunk: wiring,
    asterisk_context: wiring,
    sip_extension: sipExtension,
    sip_password: sipPassword,
    receptionist_name: z
      .string()
      .refine(
        isPlainName,
        `Use a plain name of up to ${RECEPTIONIST_NAME_MAX} characters: letters (any language), spaces, apostrophes, hyphens or full stops.`,
      ),
    noise_reduction: z.boolean(),
    english_summaries: z.boolean(),
    frustration_detection: z.boolean(),
    frustration_action: z.enum(["offer", "transfer"]),
    time_zone: z.string().min(1, "Choose a time zone."),
    retention_days: z.string(), // "" keeps call history forever
    activity_view_days: z.string(), // "" keeps records of who opened calls
    ring_seconds: wholeIn(10, 120),
    max_call_minutes: wholeIn(2, 120),
    silence_prompt_seconds: wholeIn(5, 120),
    silence_hangup_seconds: wholeIn(10, 300),
    wait_amber_seconds: wholeIn(5, 600),
    wait_red_seconds: wholeIn(10, 1200),
    dial_out_enabled: z.boolean(),
    return_calls_enabled: z.boolean(),
    return_calls_window_hours: z.enum(["24", "48", "72"]),
    meetings_enabled: z.boolean(),
    meetings_max_people: z.enum(["3", "4", "5", "6", "7", "8", "9", "10"]),
    meetings_notes_minutes: z.enum(["10", "15", "20", "30", "45", "60", "0"]),
    call_recording_enabled: z.boolean(),
    call_recording_keep_days: z.enum(["30", "90", "180", "365", ""]), // "" keeps recordings until they are deleted
    call_recording_excluded_departments: z.array(z.string()),
    call_recording_in_backups: z.boolean(),
    allow_live_transfer: z.boolean(),
    outside_line_prefix: z.string(), // checked below, only while dial-out is on (the field is hidden otherwise)
    hours_enabled: z.boolean(),
    hours: z
      .object({
        mon: dayHoursSchema, tue: dayHoursSchema, wed: dayHoursSchema, thu: dayHoursSchema,
        fri: dayHoursSchema, sat: dayHoursSchema, sun: dayHoursSchema,
      })
      .superRefine((hours, ctx) => {
        for (const [day, label] of DAYS) {
          const { open, from, to } = hours[day];
          if (!open) continue;
          if (!CLOCK.test(from) || !CLOCK.test(to)) {
            ctx.addIssue({ code: "custom", path: [day, "to"], message: `Enter ${label}'s times as HH:MM.` });
          } else if (from >= to) {
            ctx.addIssue({ code: "custom", path: [day, "to"], message: `${label} must open before it closes.` });
          }
        }
      }),
    press_zero_enabled: z.boolean(),
    after_hours_press_zero_department: z.string(),
    ai_fallback_extension: z
      .string()
      .trim()
      .min(1, "Enter the fallback extension.")
      .regex(EXTENSION_RE, "Use digits only, up to 15."),
    notification_email: z
      .string()
      .trim()
      .refine((v) => !v || z.string().email().safeParse(v).success, "Enter a valid email address."),
    email_trigger: z.enum(["all", "action_required"]),
    departments: departmentRows,
    staff: staffRows,
    staff_extension_length: z
      .string()
      .trim()
      .refine(
        (v) => !v || (/^\d{1,2}$/.test(v) && Number(v) >= EXTENSION_LENGTH_MIN && Number(v) <= EXTENSION_LENGTH_MAX),
        EXTENSION_LENGTH_MESSAGE,
      ),
    staff_strip_prefixes: z
      .string()
      .refine(prefixesValid, PREFIXES_MESSAGE)
      .refine((v) => parsePrefixes(v).length <= MAX_PREFIXES, `Up to ${MAX_PREFIXES} prefixes.`),
    staff_match_caller_name: z.boolean(),
    staff_share_mode: z.enum(["off", "domains", "anyone"]),
    staff_transcripts: z.boolean(),
    waiting_source: z.enum(["tone", "music", "custom", "silence"]),
    waiting_track: z.string(),
    waiting_file: z.string(),
    waiting_messages: waitingMessageRows,
    waiting_every: wholeIn(WAITING_EVERY[0], WAITING_EVERY[1]),
    waiting_departments: z.record(z.string(), z.object({ audio: z.string(), messages: z.boolean() })),
  }).refine((v) => !v.dial_out_enabled || PREFIX_RE.test(v.outside_line_prefix.trim()), {
    message: PREFIX_MESSAGE,
    path: ["outside_line_prefix"],
    // Checked even while another field is wrong, so every problem shows at once.
    when: () => true,
  }).superRefine((v, ctx) => {
    // Call notes (#74): nobody is asked on a cold transfer, so a person set to Ask can't be in a cold department.
    for (const i of askInColdDepartment(v.departments, v.staff)) {
      ctx.addIssue({ code: "custom", path: ["staff", i, "send_notes"], message: ASK_ON_COLD });
    }
  }).refine((v) => Number(v.wait_red_seconds) > Number(v.wait_amber_seconds), {
    message: "Red has to come after amber.",
    path: ["wait_red_seconds"],
    when: () => true,
  }).refine((v) => v.waiting_source !== "custom" || !!v.waiting_file, {
    message: "Choose an upload, or upload a file first.",
    path: ["waiting_file"],
    when: () => true,
  });
}

export type SettingsValues = z.input<ReturnType<typeof makeSchema>>;
export type SettingsPath = Path<SettingsValues>;

/** Server values -> form values. The password is write-only, so it always starts blank. */
export function valuesFrom(tenant: Tenant): SettingsValues {
  return {
    name: tenant.name,
    subdomain: tenant.subdomain,
    is_active: tenant.is_active,
    show_server_status: tenant.show_server_status,
    appointments_enabled: tenant.appointments_enabled,
    branding_allowed: tenant.branding_allowed,
    pbx_host: tenant.pbx_host,
    pbx_port: String(tenant.pbx_port),
    ami_username: tenant.ami_username,
    ami_password: "",
    ai_persona_prompt: tenant.ai_persona_prompt,
    ai_voice: (tenant.ai_voice as SupportedVoice) || "Aoede",
    receptionist_name: tenant.receptionist_name ?? "",
    ai_notice_template: tenant.ai_notice_template ?? "",
    ai_notice_enabled: tenant.ai_notice_enabled ?? true,
    email_include_transcript: tenant.email_include_transcript ?? false,
    report_attachment_domains: (tenant.report_attachment_domains ?? []).join("\n"),
    asterisk_trunk: tenant.asterisk_trunk ?? "",
    asterisk_context: tenant.asterisk_context ?? "",
    sip_extension: tenant.sip_extension ?? "",
    sip_password: "",
    noise_reduction: tenant.noise_reduction ?? true,
    english_summaries: tenant.english_summaries ?? true,
    frustration_detection: tenant.frustration_detection ?? true,
    frustration_action: tenant.frustration_action === "transfer" ? "transfer" : "offer",
    time_zone: tenant.time_zone ?? "UTC",
    retention_days: tenant.retention_days ? String(tenant.retention_days) : "",
    activity_view_days: tenant.activity_view_days === null ? "" : String(tenant.activity_view_days ?? 365),
    ring_seconds: String(tenant.ring_seconds ?? 25),
    max_call_minutes: String(tenant.max_call_minutes ?? 30),
    silence_prompt_seconds: String(tenant.silence_prompt_seconds ?? 15),
    silence_hangup_seconds: String(tenant.silence_hangup_seconds ?? 30),
    wait_amber_seconds: String(tenant.wait_amber_seconds ?? 30),
    wait_red_seconds: String(tenant.wait_red_seconds ?? 60),
    dial_out_enabled: tenant.dial_out_enabled ?? false,
    return_calls_enabled: tenant.return_calls_enabled ?? false,
    return_calls_window_hours: String(tenant.return_calls_window_hours ?? 48) as "24" | "48" | "72",
    meetings_enabled: tenant.meetings_enabled ?? false,
    meetings_max_people: String(tenant.meetings_max_people ?? 6) as SettingsValues["meetings_max_people"],
    meetings_notes_minutes: String(tenant.meetings_notes_minutes ?? 60) as SettingsValues["meetings_notes_minutes"],
    call_recording_enabled: tenant.call_recording_enabled ?? false,
    call_recording_keep_days: (tenant.call_recording_keep_days ? String(tenant.call_recording_keep_days) : "") as SettingsValues["call_recording_keep_days"],
    call_recording_excluded_departments: tenant.call_recording_excluded_departments ?? [],
    call_recording_in_backups: tenant.call_recording_in_backups ?? true,
    allow_live_transfer: tenant.allow_live_transfer ?? false,
    outside_line_prefix: tenant.outside_line_prefix ?? "",
    hours_enabled: tenant.opening_hours != null,
    // Before any hours are saved, start from Monday to Friday 09:00-18:00.
    hours: Object.fromEntries(
      DAYS.map(([day]) => [day, dayHours(tenant.opening_hours?.[day] ?? (tenant.opening_hours ? [] : undefined), !["sat", "sun"].includes(day))]),
    ) as Record<Day, DayHours>,
    ai_fallback_extension: tenant.ai_fallback_extension,
    press_zero_enabled: tenant.press_zero_enabled ?? false,
    after_hours_press_zero_department: tenant.after_hours_press_zero_department ?? "",
    notification_email: tenant.notification_email ?? "",
    email_trigger: tenant.email_trigger ?? "all",
    departments: Object.entries(tenant.department_extensions ?? {}).map(([name, extension]) =>
      departmentRow(name, extension, tenant.department_options?.[name]),
    ),
    staff: (tenant.staff_directory ?? []).map((p) => staffRow(p.name, p.extension, p.department ?? "", p.email ?? "", p.send_notes ?? "never")),
    staff_extension_length: tenant.staff_extension_length ? String(tenant.staff_extension_length) : "",
    staff_strip_prefixes: (tenant.staff_strip_prefixes ?? []).join(", "),
    staff_match_caller_name: tenant.staff_match_caller_name ?? false,
    staff_share_mode: tenant.staff_share_mode ?? "domains",
    staff_transcripts: tenant.staff_transcripts ?? false,
    ...waitingValues(tenant.waiting_audio),
  };
}

export function departmentsDict(rows: DepartmentRow[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const row of rows) {
    if (isBlankRow(row)) continue;
    out[normaliseDepartmentName(row.name)] = row.extension.trim();
  }
  return out;
}

/**
 * Each department's options under its saved name. A department left as a new one starts (warm, its own extension)
 * is left out, as the API reads a missing one, so an organisation that never changed them saves none.
 */
export function departmentOptionsDict(rows: DepartmentRow[]): Record<string, DepartmentOptions> {
  const out: Record<string, DepartmentOptions> = {};
  for (const row of rows) {
    if (isBlankRow(row)) continue;
    const reasons = row.after_hours_reasons.trim();
    const backup = row.backup_number.trim();
    if (row.transfer === "warm" && row.ring === "department" && row.hours_mode === "office" && !reasons && !backup) continue;
    out[normaliseDepartmentName(row.name)] = {
      transfer: row.transfer,
      ring: row.ring,
      ...(row.hours_mode !== "office" ? { hours_mode: row.hours_mode } : {}),
      ...(reasons ? { after_hours_reasons: reasons } : {}),
      ...(backup ? { backup_number: backup } : {}),
    };
  }
  return out;
}

/** People set to be asked about notes whose department now puts calls straight through: nobody would ask them. */
export function askInColdDepartment(departments: DepartmentRow[], staff: StaffRow[]): number[] {
  const cold = new Set(departments.filter((row) => !isBlankRow(row) && row.transfer === "cold").map((row) => normaliseDepartmentName(row.name)));
  return staff.flatMap((row, i) => (!isBlankStaffRow(row) && row.send_notes === "ask" && cold.has(row.department) ? [i] : []));
}
export const ASK_ON_COLD = "Their department puts calls straight through, so nobody would ask them. Choose Always or Never.";

/** The people to save: blank rows dropped, names tidied, no department as null. */
export function staffList(rows: StaffRow[]): StaffMember[] {
  return rows
    .filter((row) => !isBlankStaffRow(row))
        // Every row sends its email (null for none): the API keeps only what it's sent, so a row without one would clear it.
    .map((row) => ({
      name: tidyName(row.name),
      extension: row.extension.trim(),
      department: row.department || null,
      email: row.email.trim() || null,
      send_notes: row.send_notes,
    }));
}

/** The departments a person can be in: each one being edited, under the name it will save as, once, in list order. */
export function departmentChoices(rows: DepartmentRow[]): string[] {
  const names = rows.filter((row) => !isBlankRow(row)).map((row) => normaliseDepartmentName(row.name));
  return [...new Set(names.filter((name) => DEPARTMENT_RE.test(name)))];
}

/** Staff in a renamed department go with it. */
export const followDepartmentRename = (rows: StaffRow[], from: string, to: string): StaffRow[] =>
  rows.map((row) => (row.department === from ? { ...row, department: to } : row));

/** Staff in a removed department are left with none. */
export const clearDepartment = (rows: StaffRow[], name: string): StaffRow[] =>
  rows.map((row) => (row.department === name ? { ...row, department: "" } : row));

/** A wording as the API stores it: null (the standard wording) for nothing, or only spaces. */
const noticeOf = (template: string | null | undefined) => template?.trim() || null;

/**
 * The PUT body: the fields of the cards this person can change, and nothing else (the API answers 403 to a change
 * it doesn't allow). Operators alone send name/subdomain/is_active/show_server_status and the wiring. A blank password
 * means "keep the current one", so it's left out. The notice wording goes only when it changed: the API checks a
 * wording it's sent, and one that no longer fits (after a rename, say) mustn't stop everything else from saving. Who
 * calls can be emailed to goes only when it changed too.
 */
export function buildPayload(values: SettingsValues, me: Me, saved: Tenant): TenantUpdate {
  const isSuper = me.is_super_admin;
  const all: TenantUpdate = {
    pbx_host: values.pbx_host.trim(),
    pbx_port: Number(values.pbx_port.trim()),
    ami_username: values.ami_username.trim(),
    ai_persona_prompt: values.ai_persona_prompt,
    ai_voice: values.ai_voice,
    receptionist_name: tidyName(values.receptionist_name),
    ai_notice_enabled: values.ai_notice_enabled,
    noise_reduction: values.noise_reduction,
    english_summaries: values.english_summaries,
    frustration_detection: values.frustration_detection,
    frustration_action: values.frustration_action,
    time_zone: values.time_zone,
    retention_days: values.retention_days ? Number(values.retention_days) : null,
    activity_view_days: values.activity_view_days ? Number(values.activity_view_days) : null,
    ring_seconds: Number(values.ring_seconds),
    max_call_minutes: Number(values.max_call_minutes),
    silence_prompt_seconds: Number(values.silence_prompt_seconds),
    silence_hangup_seconds: Number(values.silence_hangup_seconds),
    wait_amber_seconds: Number(values.wait_amber_seconds),
    wait_red_seconds: Number(values.wait_red_seconds),
    dial_out_enabled: values.dial_out_enabled,
    return_calls_enabled: values.return_calls_enabled,
    return_calls_window_hours: Number(values.return_calls_window_hours) as 24 | 48 | 72,
    meetings_enabled: values.meetings_enabled,
    meetings_max_people: Number(values.meetings_max_people),
    meetings_notes_minutes: Number(values.meetings_notes_minutes),
    call_recording_enabled: values.call_recording_enabled,
    call_recording_keep_days: values.call_recording_keep_days ? (Number(values.call_recording_keep_days) as 30 | 90 | 180 | 365) : null,
    call_recording_excluded_departments: values.call_recording_excluded_departments,
    call_recording_in_backups: values.call_recording_in_backups,
    allow_live_transfer: values.allow_live_transfer,
    opening_hours: values.hours_enabled
      ? Object.fromEntries(DAYS.map(([day]) => [day, values.hours[day].open ? [[values.hours[day].from, values.hours[day].to]] : []]))
      : null,
    ai_fallback_extension: values.ai_fallback_extension.trim(),
    press_zero_enabled: values.press_zero_enabled,
    ...(values.after_hours_press_zero_department.trim() || saved.after_hours_press_zero_department
      ? { after_hours_press_zero_department: values.after_hours_press_zero_department.trim() || null }
      : {}),
    notification_email: values.notification_email?.trim() || null,
    email_trigger: values.email_trigger,
    email_include_transcript: values.email_include_transcript,
    report_attachment_domains: parseDomains(values.report_attachment_domains),
    department_extensions: departmentsDict(values.departments),
    // Sent with the departments, so a renamed one keeps its options and a removed one takes them with it.
    department_options: departmentOptionsDict(values.departments),
    staff_directory: staffList(values.staff),
    staff_extension_length: values.staff_extension_length.trim() ? Number(values.staff_extension_length.trim()) : null,
    staff_strip_prefixes: parsePrefixes(values.staff_strip_prefixes),
    staff_match_caller_name: values.staff_match_caller_name,
    waiting_audio: waitingSetting(values),
  };
  const body = Object.fromEntries(
    Object.entries(all).filter(([field]) => canEditField(me, field)),
  ) as TenantUpdate;
  const editable = (field: string) => canEditField(me, field);
  if (values.ami_password && editable("ami_password")) body.ami_password = values.ami_password;
  // The prefix is only on screen, and only checked, while dial-out is on; off, the saved one is kept.
  if (values.dial_out_enabled && editable("outside_line_prefix")) body.outside_line_prefix = values.outside_line_prefix.trim();
  const notice = noticeOf(values.ai_notice_template);
  if (notice !== noticeOf(saved.ai_notice_template) && editable("ai_notice_template")) body.ai_notice_template = notice;
  // Who calls can be emailed to goes only when it changed from what this form loaded: a tab opened before someone
  // changed it, saving another page, mustn't put the old choice back.
  if (values.staff_share_mode !== (saved.staff_share_mode ?? "domains") && editable("staff_share_mode")) {
    body.staff_share_mode = values.staff_share_mode;
  }
  if (values.staff_transcripts !== (saved.staff_transcripts ?? false) && editable("staff_transcripts")) {
    body.staff_transcripts = values.staff_transcripts;
  }
  if (isSuper) {
    body.name = values.name.trim();
    body.subdomain = values.subdomain.trim().toLowerCase();
    body.is_active = values.is_active;
    body.show_server_status = values.show_server_status;
    body.appointments_enabled = values.appointments_enabled;
    body.branding_allowed = values.branding_allowed;
    // A wiring name goes only when it changed (blank is none): a save for another reason never touches the wiring,
    // which starts line monitoring once both names are set.
    for (const field of WIRING_FIELDS) {
      const name = values[field].trim() || null;
      if (name !== (saved[field] ?? null)) body[field] = name;
    }
    const extension = values.sip_extension.trim() || null;
    if (extension !== (saved.sip_extension ?? null)) body.sip_extension = extension;
    if (values.sip_password) body.sip_password = values.sip_password;
  }
  return body;
}

/** Who may send each PUT field: backend/permissions.py TENANT_FIELD_CAPS. Fields not here are operators' only. */
const FIELD_CAPS: Record<string, Capability> = {
  pbx_host: "settings.reception",
  pbx_port: "settings.reception",
  ami_username: "settings.reception",
  ami_password: "settings.reception",
  ai_persona_prompt: "settings.reception",
  ai_voice: "settings.reception",
  receptionist_name: "settings.reception",
  noise_reduction: "settings.reception",
  english_summaries: "settings.reception",
  frustration_detection: "settings.reception",
  frustration_action: "settings.reception",
  // In the Opening hours card, but it is the receptionist's clock: read-only there without settings.reception.
  time_zone: "settings.reception",
  retention_days: "settings.reception",
  activity_view_days: "settings.reception",
  ring_seconds: "settings.reception",
  max_call_minutes: "settings.reception",
  silence_prompt_seconds: "settings.reception",
  silence_hangup_seconds: "settings.reception",
  wait_amber_seconds: "settings.reception",
  wait_red_seconds: "settings.reception",
  notification_email: "settings.reception",
  email_trigger: "settings.reception",
  email_include_transcript: "settings.reception",
  report_attachment_domains: "settings.reception",
  ai_notice_enabled: "settings.ai_notice",
  ai_notice_template: "settings.ai_notice",
  opening_hours: "settings.hours",
  ai_fallback_extension: "settings.departments",
  press_zero_enabled: "settings.departments",
  after_hours_press_zero_department: "settings.departments",
  allow_live_transfer: "settings.departments",
  department_extensions: "settings.departments",
  department_options: "settings.departments",
  staff_directory: "settings.staff",
  staff_extension_length: "settings.departments",
  staff_strip_prefixes: "settings.departments",
  staff_match_caller_name: "settings.departments",
  staff_share_mode: "settings.sharing",
  staff_transcripts: "settings.sharing",
  dial_out_enabled: "dial_out.manage",
  outside_line_prefix: "dial_out.manage",
  return_calls_enabled: "settings.reception",
  return_calls_window_hours: "settings.reception",
  meetings_enabled: "settings.reception",
  meetings_max_people: "settings.reception",
  meetings_notes_minutes: "settings.reception",
  call_recording_enabled: "recordings.manage",
  call_recording_keep_days: "recordings.manage",
  call_recording_excluded_departments: "recordings.manage",
  call_recording_in_backups: "recordings.manage",
  waiting_audio: "settings.reception",
};

/** May this person send this PUT field? */
export function canEditField(me: Me, field: string): boolean {
  if (me.is_super_admin) return true;
  const cap = FIELD_CAPS[field];
  if (field === "report_attachment_domains" && !fullAccess(me)) return false;
  return cap !== undefined && (can(me, "settings.view") || WITHOUT_VIEW.has(cap)) && can(me, cap);
}

// Fields a 422 can point at directly, in page order (used to focus the first one).
const DIRECT_FIELDS = [
  "name",
  "subdomain",
  "pbx_host",
  "pbx_port",
  "ami_username",
  "ami_password",
  "sip_extension",
  "sip_password",
  "asterisk_trunk",
  "asterisk_context",
  "ai_persona_prompt",
  "receptionist_name",
  "ai_notice_template",
  "ai_notice_enabled",
  "ai_voice",
  "noise_reduction",
  "english_summaries",
  "frustration_detection",
  "frustration_action",
  "ring_seconds",
  "max_call_minutes",
  "silence_prompt_seconds",
  "silence_hangup_seconds",
  "wait_amber_seconds",
  "wait_red_seconds",
  "dial_out_enabled",
  "return_calls_enabled",
  "return_calls_window_hours",
  "meetings_enabled",
  "meetings_max_people",
  "meetings_notes_minutes",
  "call_recording_enabled",
  "call_recording_keep_days",
  "allow_live_transfer",
  "outside_line_prefix",
  "staff_extension_length",
  "staff_strip_prefixes",
  "staff_match_caller_name",
  "staff_share_mode",
  "staff_transcripts",
  "time_zone",
  "retention_days",
  "activity_view_days",
  "ai_fallback_extension",
  "press_zero_enabled",
  "after_hours_press_zero_department",
  "notification_email",
  "email_trigger",
  "report_attachment_domains",
] as const satisfies readonly SettingsPath[];
const SUPER_ONLY = new Set<string>(["name", "subdomain", "is_active", "show_server_status", "appointments_enabled", "branding_allowed", ...WIRING_FIELDS, "sip_extension", "sip_password"]);
const FIELD_LABELS: Record<string, string> = {
  name: "Organisation name",
  subdomain: "Subdomain",
  is_active: "Organisation is active",
  show_server_status: "Show server status on this organisation's dashboard",
  appointments_enabled: "Appointments for this organisation",
  branding_allowed: "Allow branding",
  pbx_host: "PBX host",
  pbx_port: "AMI port",
  ami_username: "AMI username",
  ami_password: "AMI password",
  ai_persona_prompt: "Persona & instructions",
  receptionist_name: "Receptionist name",
  ai_notice_template: "AI notice",
  ai_notice_enabled: "AI notice",
  ai_voice: "Receptionist voice",
  noise_reduction: "Reduce background noise",
  english_summaries: "Write call summaries in English",
  frustration_detection: "Notice frustrated callers",
  frustration_action: "What the receptionist does then",
  time_zone: "Time zone",
  opening_hours: "Opening hours",
  retention_days: "Keep call history for",
  activity_view_days: "Keep records of who opened calls for",
  ring_seconds: "Ring a person for",
  max_call_minutes: "Longest call",
  silence_prompt_seconds: "Check on a silent caller after",
  silence_hangup_seconds: "Then hang up after",
  wait_amber_seconds: "Waiting caller turns amber after",
  wait_red_seconds: "Then red after",
  dial_out_enabled: "Staff can dial outside numbers through Keevah",
  outside_line_prefix: "Outside line prefix",
  return_calls_enabled: "Return calls",
  return_calls_window_hours: "Return calls look-back",
  meetings_enabled: "Meetings",
  meetings_max_people: "People per meeting",
  meetings_notes_minutes: "Longest time Keeva takes notes",
  call_recording_enabled: "Record calls",
  call_recording_keep_days: "Keep recordings for",
  call_recording_excluded_departments: "Departments that are not recorded",
  call_recording_in_backups: "Include recordings in backups",
  ai_fallback_extension: "Fallback extension",
  press_zero_enabled: "Callers can press 0 for a person",
  after_hours_press_zero_department: "Press 0 after office hours",
  allow_live_transfer: "Let staff send live calls to the fallback",
  notification_email: "Send call summaries to",
  email_trigger: "Which calls",
  email_include_transcript: "Include the transcript in summary emails",
  report_attachment_domains: "Allowed email domains",
  asterisk_trunk: "Trunk name",
  asterisk_context: "Route name",
  sip_extension: "AI receptionist's extension",
  sip_password: "SIP password",
  department_extensions: "Departments",
  staff_extension_length: "Extension length",
  staff_strip_prefixes: "Prefixes to take off",
  staff_match_caller_name: "Recognise staff by the caller ID name",
  staff_share_mode: "Who calls can be emailed to",
  staff_transcripts: "Staff-directory people can be sent the transcript",
  waiting_audio: "Waiting audio",
};
const DEPT_PREFIX = "department_extensions.";
const OPTIONS_PREFIX = "department_options.";
const KEY_SUFFIX = ".[key]"; // pydantic's loc for an invalid dict key
const DEPT_ORDER = 100;
const STAFF_ORDER = 10_000;
const STAFF_PREFIX = "staff_directory";
const DUPLICATE_PERSON = /^There's already someone called (.+).$/;
const EMAIL_TAKEN = /^(.+) is already used by (.+).$/;

export interface ServerFieldError {
  path: SettingsPath;
  message: string;
}

/**
 * FastAPI 422 field errors (already keyed "pbx_port", "department_extensions.billing", …) -> form
 * paths, sorted in page order. Department errors land on the row with that name: the extension
 * for a bad value, the name for a bad key. Anything that can't be placed is returned in `other`.
 */
export function resolveServerErrors(
  fieldErrors: FieldErrors,
  values: SettingsValues,
  isSuper: boolean,
): { fields: ServerFieldError[]; other: string[] } {
  const placed: Array<ServerFieldError & { order: number }> = [];
  const other: string[] = [];

  /** On the row saved under `name`, or said with the name when there's no such row. */
  const placeOnRow = (name: string, field: DepartmentField, message: string) => {
    const index = rowIndex(values.departments, (row) => normaliseDepartmentName(row.name) === name);
    if (index === null) {
      other.push(`Department ${name}: ${message}`);
      return;
    }
    const path: SettingsPath = `departments.${index}.${field}`;
    placed.push({ path, message, order: DEPT_ORDER + index * ROW_FIELDS.length + ROW_FIELDS.indexOf(field) });
  };

  for (const [key, message] of Object.entries(fieldErrors)) {
    if (key === STAFF_PREFIX || key.startsWith(`${STAFF_PREFIX}.`)) {
      const target = staffTarget(message, values);
      if (target) {
        const { index, field } = target;
        placed.push({ path: `staff.${index}.${field}`, message, order: STAFF_ORDER + 1 + index * STAFF_FIELDS.length + STAFF_FIELDS.indexOf(field) });
      } else {
        placed.push({ path: "staff", message, order: STAFF_ORDER });
      }
      continue;
    }
    if (key === "department_extensions" || key === "department_options") {
      placed.push({ path: "departments", message, order: DEPT_ORDER - 1 });
      continue;
    }
    if (key.startsWith(DEPT_PREFIX)) {
      const name = key.slice(DEPT_PREFIX.length);
      // The name for a bad key, the extension for a bad value.
      if (name.endsWith(KEY_SUFFIX)) placeOnRow(name.slice(0, -KEY_SUFFIX.length), "name", message);
      else placeOnRow(name, "extension", message);
      continue;
    }
    if (key.startsWith(OPTIONS_PREFIX)) {
      // "department_options.billing.notes_email"; the name for a bad key, or anything else about the department.
      const rest = key.slice(OPTIONS_PREFIX.length);
      const dot = rest.lastIndexOf(".");
      const field = rest.slice(dot + 1);
      if (rest.endsWith(KEY_SUFFIX)) placeOnRow(rest.slice(0, -KEY_SUFFIX.length), "name", message);
      else if (dot > 0 && OPTION_FIELDS.has(field)) placeOnRow(rest.slice(0, dot), field as DepartmentField, message);
      else placeOnRow(rest, "name", message);
      continue;
    }
    if (key.startsWith("waiting_audio.")) {
      other.push(`Waiting audio: ${message}`);
      continue;
    }
    const order = (DIRECT_FIELDS as readonly string[]).indexOf(key);
    const field = DIRECT_FIELDS[order];
    if (field && (isSuper || !SUPER_ONLY.has(field))) {
      placed.push({ path: field, message, order });
      continue;
    }
    const label = FIELD_LABELS[key];
    other.push(label ? `${label}: ${message}` : message);
  }

  placed.sort((a, b) => a.order - b.order);
  return { fields: placed.map(({ path, message }) => ({ path, message })), other };
}

/** The first department row (blank rows aside) that `test` picks, as the API checks them: in the order they're sent. */
function rowIndex(rows: DepartmentRow[], test: (row: DepartmentRow) => boolean): number | null {
  const index = rows.findIndex((row) => !isBlankRow(row) && test(row));
  return index >= 0 ? index : null;
}

const NO_DEPARTMENT = /^There's no department called (.+)\.$/;
const NEEDS_EMAIL = /^Add an email for (.+) before sending them call notes\.$/;
const CANT_ASK = /^(.+) can't be asked about notes: /;

/**
 * The field a department rule's 422 is about. The API names no field for these (backend/schemas/tenant.py
 * department_options_problem), so this finds the first row that breaks the rule. Null for any other message.
 */
export function departmentProblemPath(message: string, values: SettingsValues): SettingsPath | null {
  const at = (field: DepartmentField, test: (row: DepartmentRow) => boolean): SettingsPath | null => {
    const index = rowIndex(values.departments, test);
    return index === null ? null : `departments.${index}.${field}`;
  };
  const name = NO_DEPARTMENT.exec(message)?.[1];
  return name ? at("name", (row) => normaliseDepartmentName(row.name) === name) : null;
}

/** The staff row and field a staff rule's message is about, or null for any other message or no such row. */
function staffTarget(message: string, values: SettingsValues): { index: number; field: StaffField } | null {
  const duplicate = DUPLICATE_PERSON.exec(message)?.[1];
  if (duplicate) {
    // The later of the rows with that name, as the API checks them in order.
    const same = values.staff.flatMap((row, i) => (!isBlankStaffRow(row) && staffKey(row.name) === staffKey(duplicate) ? [i] : []));
    const index = same[1] ?? same[0];
    return index === undefined ? null : { index, field: "name" };
  }
  const taken = EMAIL_TAKEN.exec(message)?.[1];
  if (taken) {
    // The later of the rows with that address, as the API checks them in order.
    const same = values.staff.flatMap((row, i) => (!isBlankStaffRow(row) && staffEmailKey(row.email) === staffEmailKey(taken) ? [i] : []));
    const index = same[1] ?? same[0];
    return index === undefined ? null : { index, field: "email" };
  }
  const missing = NO_DEPARTMENT.exec(message)?.[1];
  if (missing) {
    const index = values.staff.findIndex((row) => !isBlankStaffRow(row) && row.department === missing);
    return index < 0 ? null : { index, field: "department" };
  }
  // Call notes (#74): backend/schemas/tenant.py staff_notes_problem names the person.
  const named = NEEDS_EMAIL.exec(message)?.[1] ?? CANT_ASK.exec(message)?.[1];
  if (named) {
    const index = values.staff.findIndex((row) => !isBlankStaffRow(row) && staffKey(row.name) === staffKey(named));
    return index < 0 ? null : { index, field: NEEDS_EMAIL.test(message) ? "email" : "send_notes" };
  }
  return null;
}

/** The field a staff rule's plain-message 422 is about (as departmentProblemPath); null for any other message. */
export function staffProblemPath(message: string, values: SettingsValues): SettingsPath | null {
  const target = staffTarget(message, values);
  return target ? `staff.${target.index}.${target.field}` : null;
}

/** aria-describedby from optional ids; undefined when there are none. */
export function describedBy(...ids: Array<string | false | null | undefined>): string | undefined {
  const list = ids.filter(Boolean);
  return list.length ? list.join(" ") : undefined;
}
