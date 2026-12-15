// Every setting the dashboard has, in page order, with where it lives and who can open it. Labels are the words
// on the page. index.test.tsx renders each page and checks every id below is on it, so a renamed or moved field
// fails a test instead of leaving the search leading nowhere.
import type { Capability } from "@/lib/capabilities";
import type { Setting } from "./search";

type Page = Pick<Setting, "page" | "path" | "who" | "scoped">;

/** An organisation settings page: reading it needs settings.view, changing it the card's capability (settings-form.ts
 * SECTIONS). */
const org = (page: string, path: string, cap: Capability): Page => ({ page, path, who: ["settings.view", cap], scoped: true });
const SETUP: Page = { page: "Setup", path: "/settings/setup", who: "setup.run", scoped: true };
const VOICE = org("Voice and greeting", "/settings/receptionist", "settings.reception");
const NOTICE = org("AI notice", "/settings/ai-notice", "settings.ai_notice");
const WAITING = org("Waiting audio", "/settings/waiting-audio", "settings.reception");
// On the Departments page, but changing it is the waiting audio's capability.
const DEPARTMENT_WAITING = org("Departments", "/settings/departments", "settings.reception");
const HOURS = org("Opening hours", "/settings/hours", "settings.hours");
const TIMING = org("Call timing", "/settings/call-timing", "settings.reception");
const DEPARTMENTS = org("Departments", "/settings/departments", "settings.departments");
// The list is settings.staff alone; the PIN and the matching options are settings.departments, with settings.view.
const STAFF_LIST: Page = { page: "Staff directory", path: "/settings/staff", who: "settings.staff", scoped: true };
const STAFF = org("Staff directory", "/settings/staff", "settings.departments");
// Who on the staff list a call can be emailed to: settings.sharing alone, like the list.
const STAFF_SHARING: Page = { page: "Staff directory", path: "/settings/staff", who: "settings.sharing", scoped: true };
const DIAL_OUT = org("Dialling out", "/settings/dial-out", "dial_out.manage");
const EMAIL_SUMMARIES = org("Email summaries", "/settings/email-summaries", "settings.reception");
const RETENTION = org("Data retention", "/settings/retention", "settings.reception");
const PHONE_SYSTEM = org("Phone system", "/settings/phone-system", "settings.reception");
const KNOWLEDGE: Page = { page: "Knowledge", path: "/settings/knowledge", who: "knowledge.view", scoped: true };
const APPOINTMENTS: Page = { page: "Appointments", path: "/settings/appointments", who: "appointments.manage", scoped: true };
const BRANDING: Page = { page: "Branding", path: "/settings/branding", who: "branding.manage", scoped: true };
const CALENDAR_APPS: Page = { page: "Calendar apps", path: "/settings/calendar-apps", who: "operators" };
const BLOCKED: Page = { page: "Blocked numbers", path: "/settings/blocked-numbers", who: "calls.block", scoped: true };
const PLATFORM_BLOCKED: Page = { page: "Blocked numbers (all organisations)", path: "/settings/platform-blocked-numbers", who: "operators" };
const CONTACTS: Page = { page: "Contacts", path: "/settings/contacts", who: "contacts.view", scoped: true };
const MEMBERS: Page = { page: "Members", path: "/settings/members", who: "members.view", scoped: true };
const ROLES: Page = { page: "Roles & permissions", path: "/settings/roles", who: "roles.manage", scoped: true };
const USAGE: Page = { page: "Usage", path: "/settings/usage", who: "usage.view", scoped: true };
const WEBHOOKS: Page = { page: "Webhooks", path: "/settings/webhooks", who: "integrations.manage", scoped: true };
const API_TOKENS: Page = { page: "API tokens", path: "/settings/api-tokens", who: "integrations.manage", scoped: true };
const CALLER_DATA: Page = { page: "Caller data requests", path: "/settings/caller-data", who: "callers.data_requests", scoped: true };
const ORGANISATIONS: Page = { page: "Organisations", path: "/settings/organisations", who: "operators" };
const ACCOUNTS: Page = { page: "Accounts", path: "/settings/accounts", who: "operators" };
const EMAIL: Page = { page: "Email server", path: "/settings/email", who: "operators" };
const AI_MODELS: Page = { page: "AI models", path: "/settings/ai-models", who: "operators" };
const PLATFORM_USAGE: Page = { page: "AI cost", path: "/settings/platform-usage", who: "operators" };
const SECURITY: Page = { page: "Sign-in security", path: "/settings/security", who: "operators" };
const BACKUPS: Page = { page: "Backups", path: "/settings/backups", who: "operators" };
const VERSION: Page = { page: "Version", path: "/settings/version", who: "operators" };
const ACCOUNT: Page = { page: "My account", path: "/account", who: "everyone" };

/** The page itself: found by its name, opened at the top. Its place is the Settings menu, or "You" for your own account. */
const whole = (page: Page, words: string[] = [], place = "Settings"): Setting => ({ ...page, label: page.page, page: place, words });

/** Super admins only, whatever the page allows. */
const superOnly = (setting: Setting): Setting => ({ ...setting, who: "operators" });

export const SETTINGS: readonly Setting[] = [
  // ---- Organisation → Setup
  whole(SETUP, ["checklist", "getting started", "onboarding", "ready"]),
  { ...SETUP, label: "Required", id: "required", words: ["checklist", "steps"] },
  { ...SETUP, label: "Optional", id: "optional", words: ["checklist", "steps"] },
  { ...SETUP, label: "Test call", id: "test-call", words: ["try a call", "check the line", "ring the receptionist"] },

  // ---- Organisation → each settings page
  whole(VOICE, ["receptionist", "persona", "greeting", "voice"]),
  whole(NOTICE, ["ai notice", "disclosure", "recording notice"]),
  whole(WAITING, ["hold music", "on hold", "waiting", "queue music"]),
  whole(HOURS, ["opening hours", "time zone", "schedule"]),
  whole(TIMING, ["call handling", "timings", "timeouts", "ring time"]),
  whole(DEPARTMENTS, ["routing", "transfer", "fallback"]),
  whole(STAFF_LIST, ["people", "names", "extensions"]),
  whole(DIAL_OUT, ["outside line", "call out", "pin"]),
  whole(EMAIL_SUMMARIES, ["email notifications", "summaries", "alerts"]),
  whole(RETENTION, ["privacy", "history", "delete"]),
  whole(PHONE_SYSTEM, ["pbx", "ami", "asterisk", "wiring", "organisation"]),
  superOnly({ ...PHONE_SYSTEM, label: "Organisation", id: "organisation", words: ["company", "tenant"] }),
  superOnly({ ...PHONE_SYSTEM, label: "Organisation name", section: "Organisation", id: "org-name", words: ["company name", "rename"] }),
  superOnly({ ...PHONE_SYSTEM, label: "Subdomain", section: "Organisation", id: "org-subdomain", words: ["address", "url", "slug"] }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "Organisation is active",
    section: "Organisation",
    id: "org-active",
    words: ["deactivate", "disable", "suspend", "enable"],
  }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "Show server status on this organisation's dashboard",
    section: "Organisation",
    id: "org-server-status",
    words: ["health", "system status"],
  }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "Allow branding",
    section: "Organisation",
    id: "org-branding",
    words: ["logo", "colour", "white label", "let this organisation brand"],
  }),

  { ...PHONE_SYSTEM, label: "PBX connection", id: "pbx", words: ["phone system", "asterisk", "grandstream", "yeastar", "ami"] },
  { ...PHONE_SYSTEM, label: "PBX host / IP", section: "PBX connection", id: "pbx-host", words: ["ip address", "server", "phone system"] },
  { ...PHONE_SYSTEM, label: "AMI port", section: "PBX connection", id: "pbx-port", words: ["pbx port"] },
  { ...PHONE_SYSTEM, label: "AMI username", section: "PBX connection", id: "ami-username", words: ["pbx login", "user name"] },
  { ...PHONE_SYSTEM, label: "AMI password", section: "PBX connection", id: "ami-password", words: ["pbx password", "secret"] },
  { ...PHONE_SYSTEM, label: "Test connection", section: "PBX connection", id: "pbx", words: ["test pbx", "check pbx", "ping"] },
  superOnly({
    ...PHONE_SYSTEM,
    label: "AI receptionist's extension",
    section: "PBX connection",
    id: "sip-extension",
    words: ["phone system wiring", "sip extension", "ai extension"],
  }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "SIP password",
    section: "PBX connection",
    id: "sip-password",
    words: ["phone system wiring", "extension password"],
  }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "Trunk name",
    section: "PBX connection",
    id: "asterisk-trunk",
    words: ["phone system wiring", "asterisk", "pjsip", "endpoint"],
  }),
  superOnly({
    ...PHONE_SYSTEM,
    label: "Route name",
    section: "PBX connection",
    id: "asterisk-context",
    words: ["phone system wiring", "asterisk", "dialplan", "context"],
  }),

  { ...VOICE, label: "Voice and greeting", id: "receptionist", words: ["assistant", "bot", "agent"] },
  {
    ...VOICE,
    label: "Persona & instructions",
    section: "Voice and greeting",
    id: "ai-persona",
    words: ["prompt", "greeting", "tone", "script", "faq", "personality"],
  },
  { ...VOICE, label: "Receptionist name", section: "Voice and greeting", id: "ai-receptionist-name", words: ["introduces"] },
  {
    ...NOTICE,
    label: "AI notice",
    id: "ai-notice",
    words: ["disclosure", "recording notice", "announcement", "transcribed", "compliance", "legal"],
  },
  {
    ...NOTICE,
    label: "Play this notice on calls",
    section: "AI notice",
    id: "ai-notice-enabled",
    words: ["ai notice", "disclosure", "recording notice", "turn off"],
  },
  { ...VOICE, label: "Receptionist voice", section: "Voice and greeting", id: "ai-voice", words: ["accent", "sound", "speaker"] },
  {
    ...VOICE,
    label: "Reduce background noise on callers' audio",
    section: "Voice and greeting",
    id: "noise-reduction",
    words: ["noise reduction", "echo", "hiss", "audio quality"],
  },
  {
    ...VOICE,
    label: "Write call summaries in English",
    section: "Voice and greeting",
    id: "english-summaries",
    words: ["english", "summary", "summaries", "translate", "language", "arabic"],
  },
  {
    ...VOICE,
    label: "Notice frustrated callers",
    section: "Voice and greeting",
    id: "frustration-detection",
    words: ["needs attention", "angry", "upset", "unhappy", "complaint", "human", "escalate", "frustration"],
  },
  {
    ...DEPARTMENTS,
    label: "Fallback extension",
    section: "Fallback extension",
    id: "ai-fallback",
    words: ["operator", "default extension", "transfer", "unavailable"],
  },
  {
    ...DEPARTMENTS,
    label: "Let staff send live calls to the fallback",
    section: "Fallback extension",
    id: "allow-live-transfer",
    words: ["take over", "takeover", "live call", "transfer now", "interrupt", "send to fallback"],
  },

  { ...WAITING, label: "Waiting audio", id: "waiting-audio", words: ["hold music", "hold tone", "on hold"] },
  {
    ...WAITING,
    label: "What callers hear while they wait",
    section: "Waiting audio",
    id: "waiting-source",
    words: ["hold tone", "built-in music", "hold music", "silence", "calm piano", "ambient"],
  },
  {
    ...WAITING,
    label: "Waiting messages",
    section: "Waiting audio",
    id: "waiting-messages",
    words: ["thanks for waiting", "announcement", "message on hold", "every seconds"],
  },
  {
    ...WAITING,
    label: "Upload hold music",
    section: "Uploads",
    id: "waiting-uploads",
    words: ["mp3", "wav", "upload", "your own music", "recording", "rights"],
  },
  { ...WAITING, label: "Test the waiting audio", section: "Test call", id: "waiting-test", words: ["ring", "try"] },
  {
    ...DEPARTMENT_WAITING,
    label: "Waiting audio by department",
    id: "department-waiting",
    words: ["hold music", "department music", "on hold", "waiting"],
  },

  { ...TIMING, label: "Call timing", id: "call-handling", words: ["timings", "timeouts"] },
  {
    ...TIMING,
    label: "Ring a person for",
    section: "Call timing",
    id: "call-ring_seconds",
    words: ["ring time", "transfer", "no answer", "timeout", "seconds"],
  },
  {
    ...TIMING,
    label: "Longest call",
    section: "Call timing",
    id: "call-max_call_minutes",
    words: ["maximum call length", "call limit", "duration", "minutes"],
  },
  {
    ...TIMING,
    label: "Check on a silent caller after",
    section: "Call timing",
    id: "call-silence_prompt_seconds",
    words: ["silence", "quiet", "dead air", "still there"],
  },
  {
    ...TIMING,
    label: "Then hang up after",
    section: "Call timing",
    id: "call-silence_hangup_seconds",
    words: ["silence", "hang up", "disconnect", "end call"],
  },
  {
    ...TIMING,
    label: "Waiting caller turns amber after",
    section: "Call timing",
    id: "call-wait_amber_seconds",
    words: ["reception", "waiting", "amber"],
  },
  {
    ...TIMING,
    label: "Then red after",
    section: "Call timing",
    id: "call-wait_red_seconds",
    words: ["reception", "waiting", "red"],
  },
  {
    ...DIAL_OUT,
    label: "Staff can dial outside numbers through Keevah",
    section: "Dialling out",
    id: "dial-out-enabled",
    words: ["dial out", "outbound", "outside line", "call out", "external calls"],
  },
  {
    ...VOICE,
    label: "Meetings",
    section: "Meetings",
    id: "meetings-enabled",
    words: ["meeting", "conference", "three-way", "add someone", "bring someone in", "conference call"],
  },
  {
    ...VOICE,
    label: "People per meeting",
    section: "Meetings",
    id: "meetings-max-people",
    words: ["meeting size", "most people", "limit", "conference"],
  },
  {
    ...TIMING,
    label: "Put callers returning a missed call through to the colleague who rang them",
    section: "Return calls",
    id: "return-calls-enabled",
    words: ["return call", "call back", "callback", "missed call", "ring back", "returning a call"],
  },
  // The prefix only shows while dial-out is on, so it opens at the switch above it.
  {
    ...DIAL_OUT,
    label: "Outside line prefix",
    section: "Dialling out",
    id: "dial-out-enabled",
    words: ["dial out", "9 for an outside line", "outbound"],
  },

  { ...EMAIL_SUMMARIES, label: "Email summaries", id: "notifications", words: ["alerts", "summaries", "emails"] },
  { ...EMAIL_SUMMARIES, label: "Report attachments", id: "report-attachments", words: ["attachments", "domains", "scheduled reports"] },
  {
    ...EMAIL_SUMMARIES,
    label: "Send call summaries to",
    section: "Email summaries",
    id: "notification-email",
    words: ["email address", "recipient", "inbox", "notify"],
  },
  {
    ...EMAIL_SUMMARIES,
    label: "Which calls",
    section: "Email summaries",
    id: "email-trigger",
    words: ["follow-up", "only important", "action required", "filter"],
  },
  {
    ...EMAIL_SUMMARIES,
    label: "Include the transcript in summary emails",
    section: "Email summaries",
    id: "email-transcript",
    words: ["conversation"],
  },
  { ...EMAIL_SUMMARIES, label: "Send a test email", section: "Email summaries", id: "notifications", words: ["test email"] },

  {
    ...DEPARTMENTS,
    label: "Departments",
    id: "departments",
    words: ["teams", "transfer", "extensions", "put through", "routing"],
  },
  {
    ...DEPARTMENTS,
    label: "Warm or cold transfer",
    section: "Departments",
    id: "departments",
    words: ["transfer", "consult", "announce", "blind transfer"],
  },
  {
    ...DEPARTMENTS,
    label: "Send notes",
    section: "Departments",
    id: "departments",
    words: ["notes email", "handover", "transfer notes"],
  },
  {
    ...STAFF_LIST,
    label: "Staff",
    id: "staff",
    words: ["people", "person", "employees", "colleagues", "directory", "names", "transfer"],
  },
  {
    ...STAFF_SHARING,
    label: "Who calls can be emailed to",
    id: "staff-sharing",
    words: ["email a call", "share a call", "send a call", "staff email", "gmail", "outlook", "domains"],
  },
  {
    ...STAFF,
    label: "Dial-out PIN",
    section: "Staff directory",
    id: "staff",
    words: ["pin", "pin code", "dial out", "passcode", "outbound"],
  },
  {
    ...STAFF,
    label: "Staff recognition",
    id: "staff-recognition",
    words: ["caller id", "recognise", "recognize", "greet by name", "colleague", "extension"],
  },
  {
    ...STAFF,
    label: "Extension length",
    section: "Staff recognition",
    id: "staff-extension-length",
    words: ["caller id", "digits", "full number"],
  },
  {
    ...STAFF,
    label: "Prefixes to take off",
    section: "Staff recognition",
    id: "staff-strip-prefixes",
    words: ["caller id", "prefix", "ring group", "strip"],
  },
  {
    ...STAFF,
    label: "Recognise staff by the caller ID name",
    section: "Staff recognition",
    id: "staff-match-caller-name",
    words: ["caller name", "display name", "recognize"],
  },
  {
    ...STAFF,
    label: "Test recognition",
    section: "Staff recognition",
    id: "staff-recognition-test",
    words: ["caller id", "test", "who is calling", "recognize"],
  },
  {
    ...HOURS,
    label: "Opening hours",
    id: "hours",
    words: ["business hours", "office hours", "schedule", "open", "closed", "after hours", "days", "weekend"],
  },
  { ...HOURS, label: "Time zone", section: "Opening hours", id: "time-zone", words: ["timezone", "clock", "tz"] },
  {
    ...HOURS,
    label: "Set opening hours",
    section: "Opening hours",
    id: "hours-enabled",
    words: ["business hours", "always open", "office hours"],
  },
  { ...RETENTION, label: "Data retention", id: "retention", words: ["privacy", "gdpr", "delete", "keep", "history"] },
  {
    ...RETENTION,
    label: "Keep call history for",
    section: "Data retention",
    id: "retention-days",
    words: ["retention", "delete old calls", "purge", "gdpr", "privacy"],
  },
  superOnly({ ...RETENTION, label: "Danger zone", id: "danger-zone", words: ["delete", "remove", "erase"] }),
  superOnly({
    ...RETENTION,
    label: "Clear history",
    section: "Danger zone",
    id: "danger-zone",
    words: ["erase calls", "wipe", "delete call logs"],
  }),
  superOnly({
    ...RETENTION,
    label: "Remove organisation",
    section: "Danger zone",
    id: "danger-zone",
    words: ["delete organisation", "close account"],
  }),

  // ---- Organisation → Knowledge
  whole(KNOWLEDGE, ["knowledge base", "faq", "answers", "information"]),
  { ...KNOWLEDGE, label: "Ask Keevah", id: "ask", words: ["try a question", "test answers"] },
  { ...KNOWLEDGE, label: "Documents", id: "documents", words: ["upload", "pdf", "files", "catalogue"] },
  { ...KNOWLEDGE, label: "URL links", id: "links", words: ["website", "web pages", "url"] },
  { ...KNOWLEDGE, label: "Notes", id: "notes", words: ["faq", "answers"] },
  {
    ...KNOWLEDGE,
    label: "Questions to answer",
    id: "couldnt-answer",
    words: ["couldn't answer", "unanswered questions", "gaps", "missing answers"],
  },

  // ---- Organisation → Appointments
  whole(APPOINTMENTS, [
    "booking",
    "appointments",
    "calendar",
    "google calendar",
    "outlook",
    "microsoft 365",
    "appointment types",
    "slots",
  ]),
  {
    ...APPOINTMENTS,
    label: "Let Keevah book appointments on calls",
    section: "Booking on calls",
    id: "appointments-enabled",
    words: ["booking", "turn on booking", "book appointments"],
  },
  { ...APPOINTMENTS, label: "Calendars", id: "calendars", words: ["connect a calendar", "google calendar", "outlook", "reconnect"] },
  {
    ...APPOINTMENTS,
    label: "Appointment types",
    id: "appointment-types",
    words: ["services", "length", "duration", "buffer"],
  },
  { ...APPOINTMENTS, label: "Bookable hours", id: "bookable-hours", words: ["availability", "booking hours", "slots"] },
  {
    ...APPOINTMENTS,
    label: "Booking rules",
    id: "booking-rules",
    words: ["how far ahead", "minimum notice", "start times", "slots"],
  },

  // ---- Organisation → Branding
  whole(BRANDING, ["logo", "colour", "color", "brand", "theme", "email footer", "white label", "appearance"]),
  {
    ...BRANDING,
    label: "Theme",
    id: "brand-theme",
    words: ["themes", "palette", "look", "corporate blue", "emerald", "slate", "sand", "high contrast"],
  },
  { ...BRANDING, label: "Colours", id: "brand-colour", words: ["brand colour", "brand color", "primary colour", "colors"] },
  { ...BRANDING, label: "Brand", section: "Colours", id: "brand-color", words: ["brand colour", "brand color", "button colour"] },
  { ...BRANDING, label: "Accent", section: "Colours", id: "accent-color", words: ["accent colour", "accent color", "highlight colour"] },
  { ...BRANDING, label: "Sidebar", section: "Colours", id: "sidebar-color", words: ["sidebar colour", "sidebar color", "menu colour"] },
  {
    ...BRANDING,
    label: "Typeface",
    id: "brand-typeface",
    words: ["font", "fonts", "upload a font", "font file", "custom font", "woff", "woff2", "inter", "ibm plex", "noto", "arabic"],
  },
  { ...BRANDING, label: "Email footer", id: "brand-footer", words: ["footer line", "signature", "address in emails"] },
  { ...BRANDING, label: "Logos", id: "brand-logos", words: ["upload logo", "dark logo", "picture", "image"] },
  {
    ...BRANDING,
    label: "Sign-in page",
    id: "brand-signin",
    words: ["login page", "sign in page", "sign-in link", "login link", "welcome line", "welcome message"],
  },
  { ...BRANDING, label: "Preview", id: "brand-preview", words: ["how it looks"] },

  // ---- Organisation → Contacts, Users, Usage
  whole(BLOCKED, ["spam", "robocalls", "block", "blocklist", "unblock", "allow list", "nuisance calls", "auto-block"]),
  whole(CONTACTS, ["phone book", "address book", "numbers", "dial out", "outside numbers", "speed dial", "callers"]),
  {
    ...CONTACTS,
    label: "Returning callers",
    id: "returning-callers",
    words: ["recognise callers", "welcome back", "caller id", "save callers as contacts", "look back", "country code"],
  },
  whole(MEMBERS, ["people", "team", "users", "invite", "roles", "permissions", "owners", "admins", "managers", "staff", "departments"]),
  whole(ROLES, ["roles", "permissions", "access", "custom role", "receptionist", "templates", "what people can do"]),
  whole(USAGE, ["minutes", "calls this month", "consumption", "billing"]),

  // ---- Organisation → Integrations
  whole(WEBHOOKS, ["integrations", "zapier", "make", "crm", "helpdesk", "events", "notify another system", "signing secret"]),
  whole(API_TOKENS, ["api", "integrations", "access token", "api key", "developer", "zapier", "crm"]),

  // ---- Organisation → Privacy
  whole(CALLER_DATA, ["privacy", "gdpr", "data request", "subject access", "erase", "delete a caller", "right to be forgotten", "export a caller", "don't record", "opt out"]),

  // ---- Platform (super admins)
  whole(ORGANISATIONS, ["tenants", "clients", "customers", "add organisation", "new organisation"]),
  whole(ACCOUNTS, ["users", "logins", "people", "operators", "super admins", "switch off"]),

  whole(EMAIL, ["smtp", "mail server", "outgoing mail"]),
  { ...EMAIL, label: "Connection", id: "email-settings", words: ["smtp", "mail server"] },
  { ...EMAIL, label: "SMTP host / server", section: "Connection", id: "smtp-host", words: ["mail server"] },
  { ...EMAIL, label: "Port", section: "Connection", id: "smtp-port", words: ["smtp port"] },
  { ...EMAIL, label: "SMTP username", section: "Connection", id: "smtp-user", words: ["login"] },
  { ...EMAIL, label: "SMTP password", section: "Connection", id: "smtp-pwd", words: ["mail password"] },
  { ...EMAIL, label: "From email address", section: "Connection", id: "smtp-from", words: ["sender", "reply"] },
  { ...EMAIL, label: "Use TLS / STARTTLS encryption", section: "Connection", id: "smtp-tls", words: ["ssl", "secure"] },

  whole(AI_MODELS, ["gemini", "google", "llm"]),
  { ...AI_MODELS, label: "API key", id: "gemini-api-key", words: ["gemini key", "google key"] },
  { ...AI_MODELS, label: "Models", id: "models", words: ["gemini"] },
  { ...AI_MODELS, label: "Voice model", section: "Models", id: "model-live_model", words: ["live model", "realtime"] },
  { ...AI_MODELS, label: "Summary model", section: "Models", id: "model-summary_model", words: ["summaries"] },
  {
    ...AI_MODELS,
    label: "Backup summary model",
    section: "Models",
    id: "model-summary_fallback_model",
    words: ["fallback"],
  },

  whole(CALENDAR_APPS, ["google", "microsoft", "outlook", "oauth", "calendar apps", "client id"]),
  { ...CALENDAR_APPS, label: "Redirect URI", id: "redirect-uri", words: ["callback url", "oauth"] },
  { ...CALENDAR_APPS, label: "Google Calendar", id: "calendar-google", words: ["google cloud", "client id", "client secret"] },
  {
    ...CALENDAR_APPS,
    label: "Microsoft 365 (Outlook)",
    id: "calendar-microsoft",
    words: ["entra", "azure", "outlook", "client id", "client secret", "tenant id"],
  },

  whole(PLATFORM_BLOCKED, ["spam", "robocalls", "blocklist", "every organisation", "platform-wide"]),
  whole(PLATFORM_USAGE, ["ai cost", "spend", "billing", "every organisation"]),
  { ...PLATFORM_USAGE, label: "AI cost rates", id: "rates", words: ["pricing", "price"] },
  { ...PLATFORM_USAGE, label: "Currency", section: "AI cost rates", id: "rates-currency", words: ["usd"] },
  { ...PLATFORM_USAGE, label: "Per minute", section: "AI cost rates", id: "rates-per_minute", words: ["price", "rate"] },
  { ...PLATFORM_USAGE, label: "Per call", section: "AI cost rates", id: "rates-per_call", words: ["price", "rate"] },

  whole(SECURITY, ["login security", "lockout"]),
  { ...SECURITY, label: "Wrong passwords", id: "lockout", words: ["lockout", "lock out", "failed sign-ins", "brute force"] },
  {
    ...SECURITY,
    label: "Lock an account after",
    section: "Wrong passwords",
    id: "policy-lockout_threshold",
    words: ["lockout", "attempts"],
  },
  // On the page these read "Within, and locked for" and "At least", which say nothing on their own.
  {
    ...SECURITY,
    label: "Locked for",
    section: "Wrong passwords",
    id: "policy-lockout_minutes",
    words: ["within", "lockout", "minutes"],
  },
  { ...SECURITY, label: "Passwords", id: "passwords", words: ["password rules", "password policy", "complexity"] },
  {
    ...SECURITY,
    label: "Shortest password",
    section: "Passwords",
    id: "policy-password_min_length",
    words: ["at least", "characters", "password length", "minimum length", "password rules"],
  },
  {
    ...SECURITY,
    label: "Require upper and lower case, a digit and a symbol",
    section: "Passwords",
    id: "policy-password_require_mix",
    words: ["complexity", "symbols", "password rules", "passphrase"],
  },
  { ...SECURITY, label: "Two-step sign-in", id: "two-step", words: ["2-step", "2fa", "mfa", "two factor", "authenticator"] },
  {
    ...SECURITY,
    label: "Require two-step sign-in for admins and super admins",
    section: "Two-step sign-in",
    id: "policy-require_two_step_for_admins",
    words: ["2-step", "2fa", "mfa", "two factor", "authenticator"],
  },
  { ...SECURITY, label: "Staying signed in", id: "sessions", words: ["session length", "timeout", "remember me"] },
  {
    ...SECURITY,
    label: "Keep a device signed in for",
    section: "Staying signed in",
    id: "policy-session_days",
    words: ["session length", "days", "remember me"],
  },
  {
    ...SECURITY,
    label: "Renew the sign-in every",
    section: "Staying signed in",
    id: "policy-access_minutes",
    words: ["token", "refresh", "minutes"],
  },
  whole(BACKUPS, ["backup", "restore", "nas", "s3", "smb", "network share", "cloud storage", "disaster recovery"]),
  { ...BACKUPS, label: "Where backups go", id: "backup-location", words: ["backup folder", "nas", "smb", "s3", "bucket"] },
  { ...BACKUPS, label: "Test connection", section: "Where backups go", id: "backup-location", words: ["backup location"] },
  { ...BACKUPS, label: "Encryption key", id: "backup-key", words: ["age key", "public key", "backup key"] },
  { ...BACKUPS, label: "When and how many", id: "backup-schedule", words: ["backup schedule", "retention", "nightly", "weekly", "monthly"] },
  { ...BACKUPS, label: "Who hears how it went", id: "backup-notify", words: ["backup emails", "backup notifications"] },
  { ...BACKUPS, label: "Back up now", id: "backup-now", words: ["manual backup", "backup one organisation", "download backup", "label", "keep backup", "pin backup"] },
  { ...BACKUPS, label: "Backups", id: "backup-list", words: ["list of backups", "download a backup", "checksum", "kept backups", "unpin", "manual backups"] },
  { ...BACKUPS, label: "Restore", id: "backup-restore", words: ["restore a backup", "move server", "migrate", "upload backup"] },
  whole(VERSION, ["roll back", "rollback", "downgrade", "previous version", "undo update", "installed version", "automatic rollback", "earlier versions"]),

  // ---- You → My account (everyone)
  whole(ACCOUNT, ["profile", "my details", "me"], "You"),
  { ...ACCOUNT, label: "Profile", id: "profile", words: ["my details"] },
  { ...ACCOUNT, label: "Name", section: "Profile", id: "profile-name", words: ["my name", "full name"] },
  { ...ACCOUNT, label: "Phone", section: "Profile", id: "profile-phone", words: ["mobile", "telephone", "number"] },
  { ...ACCOUNT, label: "Change email", section: "Profile", id: "profile", words: ["email address", "sign-in email"] },
  { ...ACCOUNT, label: "My extension", words: ["extension", "my phone", "take call", "desk phone"], who: "calls.take" },
  { ...ACCOUNT, label: "Password", id: "password", words: ["change password", "new password"] },
  {
    ...ACCOUNT,
    label: "Two-step sign-in",
    id: "two-step",
    words: ["2-step", "2fa", "mfa", "two factor", "authenticator", "recovery codes"],
  },
  { ...ACCOUNT, label: "Signed-in devices", id: "devices", words: ["sessions", "sign out everywhere", "log out"] },
  { ...ACCOUNT, label: "Recent activity", id: "activity", words: ["sign-in history", "login history"] },
];
