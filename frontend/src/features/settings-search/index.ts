// Every setting the dashboard has, in page order, with where it lives and who can open it. Labels are the words
// on the page. index.test.tsx renders each page and checks every id below is on it, so a renamed or moved field
// fails a test instead of leaving the search leading nowhere.
import { ADMIN_ROLES, ALL_ROLES, SUPER_ADMIN_ONLY } from "@/lib/roles";
import type { Setting } from "./search";

type Page = Pick<Setting, "page" | "path" | "roles" | "scoped">;

const SETUP: Page = { page: "Setup", path: "/settings/setup", roles: ADMIN_ROLES, scoped: true };
const RECEPTION: Page = { page: "Reception settings", path: "/settings/reception", roles: ADMIN_ROLES, scoped: true };
const KNOWLEDGE: Page = { page: "Knowledge", path: "/settings/knowledge", roles: ADMIN_ROLES, scoped: true };
const CONTACTS: Page = { page: "Contacts", path: "/settings/contacts", roles: ADMIN_ROLES, scoped: true };
const USERS: Page ={ page: "Users", path: "/settings/users", roles: ADMIN_ROLES, scoped: true };
const USAGE: Page = { page: "Usage", path: "/settings/usage", roles: ADMIN_ROLES, scoped: true };
const ORGANISATIONS: Page = { page: "Organisations", path: "/settings/organisations", roles: SUPER_ADMIN_ONLY };
const EMAIL: Page = { page: "Email server", path: "/settings/email", roles: SUPER_ADMIN_ONLY };
const AI_MODELS: Page = { page: "AI models", path: "/settings/ai-models", roles: SUPER_ADMIN_ONLY };
const PLATFORM_USAGE: Page = { page: "Usage & AI cost", path: "/settings/platform-usage", roles: SUPER_ADMIN_ONLY };
const SECURITY: Page = { page: "Sign-in security", path: "/settings/security", roles: SUPER_ADMIN_ONLY };
const ACCOUNT: Page = { page: "My account", path: "/account", roles: ALL_ROLES };

/** The page itself: found by its name, opened at the top. Its place is the Settings menu, or "You" for your own account. */
const whole = (page: Page, words: string[] = [], place = "Settings"): Setting => ({ ...page, label: page.page, page: place, words });

/** Super admins only, whatever the page allows. */
const superOnly = (setting: Setting): Setting => ({ ...setting, roles: SUPER_ADMIN_ONLY });

export const SETTINGS: readonly Setting[] = [
  // ---- Organisation → Setup
  whole(SETUP, ["checklist", "getting started", "onboarding", "ready"]),
  { ...SETUP, label: "Required", id: "required", words: ["checklist", "steps"] },
  { ...SETUP, label: "Optional", id: "optional", words: ["checklist", "steps"] },
  { ...SETUP, label: "Test call", id: "test-call", words: ["try a call", "check the line", "ring the receptionist"] },

  // ---- Organisation → Reception settings
  whole(RECEPTION, ["receptionist", "calls", "configuration"]),
  superOnly({ ...RECEPTION, label: "Organisation", id: "organisation", words: ["company", "tenant"] }),
  superOnly({ ...RECEPTION, label: "Organisation name", section: "Organisation", id: "org-name", words: ["company name", "rename"] }),
  superOnly({ ...RECEPTION, label: "Subdomain", section: "Organisation", id: "org-subdomain", words: ["address", "url", "slug"] }),
  superOnly({
    ...RECEPTION,
    label: "Organisation is active",
    section: "Organisation",
    id: "org-active",
    words: ["deactivate", "disable", "suspend", "enable"],
  }),
  superOnly({
    ...RECEPTION,
    label: "Show server status on this organisation's dashboard",
    section: "Organisation",
    id: "org-server-status",
    words: ["health", "system status"],
  }),

  { ...RECEPTION, label: "PBX connection", id: "pbx", words: ["phone system", "asterisk", "grandstream", "yeastar", "ami"] },
  { ...RECEPTION, label: "PBX host / IP", section: "PBX connection", id: "pbx-host", words: ["ip address", "server", "phone system"] },
  { ...RECEPTION, label: "AMI port", section: "PBX connection", id: "pbx-port", words: ["pbx port"] },
  { ...RECEPTION, label: "AMI username", section: "PBX connection", id: "ami-username", words: ["pbx login", "user name"] },
  { ...RECEPTION, label: "AMI password", section: "PBX connection", id: "ami-password", words: ["pbx password", "secret"] },
  { ...RECEPTION, label: "Test connection", section: "PBX connection", id: "pbx", words: ["test pbx", "check pbx", "ping"] },
  superOnly({
    ...RECEPTION,
    label: "AI receptionist's extension",
    section: "PBX connection",
    id: "sip-extension",
    words: ["phone system wiring", "sip extension", "ai extension"],
  }),
  superOnly({
    ...RECEPTION,
    label: "SIP password",
    section: "PBX connection",
    id: "sip-password",
    words: ["phone system wiring", "extension password"],
  }),
  superOnly({
    ...RECEPTION,
    label: "Trunk name",
    section: "PBX connection",
    id: "asterisk-trunk",
    words: ["phone system wiring", "asterisk", "pjsip", "endpoint"],
  }),
  superOnly({
    ...RECEPTION,
    label: "Route name",
    section: "PBX connection",
    id: "asterisk-context",
    words: ["phone system wiring", "asterisk", "dialplan", "context"],
  }),

  { ...RECEPTION, label: "AI receptionist", id: "receptionist", words: ["assistant", "bot", "agent"] },
  {
    ...RECEPTION,
    label: "Persona & instructions",
    section: "AI receptionist",
    id: "ai-persona",
    words: ["prompt", "greeting", "tone", "script", "faq", "personality"],
  },
  { ...RECEPTION, label: "Receptionist name", section: "AI receptionist", id: "ai-receptionist-name", words: ["introduces"] },
  {
    ...RECEPTION,
    label: "AI notice",
    section: "AI receptionist",
    id: "ai-notice",
    words: ["disclosure", "recording notice", "announcement", "transcribed", "compliance", "legal"],
  },
  {
    ...RECEPTION,
    label: "Play this notice on calls",
    section: "AI receptionist",
    id: "ai-notice-enabled",
    words: ["ai notice", "disclosure", "recording notice", "turn off"],
  },
  { ...RECEPTION, label: "Receptionist voice", section: "AI receptionist", id: "ai-voice", words: ["accent", "sound", "speaker"] },
  {
    ...RECEPTION,
    label: "Reduce background noise on callers' audio",
    section: "AI receptionist",
    id: "noise-reduction",
    words: ["noise reduction", "echo", "hiss", "audio quality"],
  },
  {
    ...RECEPTION,
    label: "Fallback extension",
    section: "AI receptionist",
    id: "ai-fallback",
    words: ["operator", "default extension", "transfer", "unavailable"],
  },

  { ...RECEPTION, label: "Call handling", id: "call-handling", words: ["timings", "timeouts"] },
  {
    ...RECEPTION,
    label: "Ring a person for",
    section: "Call handling",
    id: "call-ring_seconds",
    words: ["ring time", "transfer", "no answer", "timeout", "seconds"],
  },
  {
    ...RECEPTION,
    label: "Longest call",
    section: "Call handling",
    id: "call-max_call_minutes",
    words: ["maximum call length", "call limit", "duration", "minutes"],
  },
  {
    ...RECEPTION,
    label: "Check on a silent caller after",
    section: "Call handling",
    id: "call-silence_prompt_seconds",
    words: ["silence", "quiet", "dead air", "still there"],
  },
  {
    ...RECEPTION,
    label: "Then hang up after",
    section: "Call handling",
    id: "call-silence_hangup_seconds",
    words: ["silence", "hang up", "disconnect", "end call"],
  },
  {
    ...RECEPTION,
    label: "Staff can dial outside numbers through Keevah",
    section: "Call handling",
    id: "dial-out-enabled",
    words: ["dial out", "outbound", "outside line", "call out", "external calls"],
  },
  // The prefix only shows while dial-out is on, so it opens at the switch above it.
  {
    ...RECEPTION,
    label: "Outside line prefix",
    section: "Call handling",
    id: "dial-out-enabled",
    words: ["dial out", "9 for an outside line", "outbound"],
  },

  { ...RECEPTION, label: "Email notifications", id: "notifications", words: ["alerts", "summaries", "emails"] },
  {
    ...RECEPTION,
    label: "Send call summaries to",
    section: "Email notifications",
    id: "notification-email",
    words: ["email address", "recipient", "inbox", "notify"],
  },
  {
    ...RECEPTION,
    label: "Which calls",
    section: "Email notifications",
    id: "email-trigger",
    words: ["follow-up", "only important", "action required", "filter"],
  },
  {
    ...RECEPTION,
    label: "Include the transcript in summary emails",
    section: "Email notifications",
    id: "email-transcript",
    words: ["conversation"],
  },
  { ...RECEPTION, label: "Send a test email", section: "Email notifications", id: "notifications", words: ["test email"] },

  {
    ...RECEPTION,
    label: "Departments",
    id: "departments",
    words: ["teams", "transfer", "extensions", "put through", "routing"],
  },
  {
    ...RECEPTION,
    label: "Warm or cold transfer",
    section: "Departments",
    id: "departments",
    words: ["transfer", "consult", "announce", "blind transfer"],
  },
  {
    ...RECEPTION,
    label: "Send notes",
    section: "Departments",
    id: "departments",
    words: ["notes email", "handover", "transfer notes"],
  },
  {
    ...RECEPTION,
    label: "Staff",
    id: "staff",
    words: ["people", "person", "employees", "colleagues", "directory", "names", "transfer"],
  },
  {
    ...RECEPTION,
    label: "Dial-out PIN",
    section: "Staff",
    id: "staff",
    words: ["pin", "pin code", "dial out", "passcode", "outbound"],
  },
  {
    ...RECEPTION,
    label: "Opening hours",
    id: "hours",
    words: ["business hours", "office hours", "schedule", "open", "closed", "after hours", "days", "weekend"],
  },
  { ...RECEPTION, label: "Time zone", section: "Opening hours", id: "time-zone", words: ["timezone", "clock", "tz"] },
  {
    ...RECEPTION,
    label: "Set opening hours",
    section: "Opening hours",
    id: "hours-enabled",
    words: ["business hours", "always open", "office hours"],
  },
  { ...RECEPTION, label: "Data retention", id: "retention", words: ["privacy", "gdpr", "delete", "keep", "history"] },
  {
    ...RECEPTION,
    label: "Keep call history for",
    section: "Data retention",
    id: "retention-days",
    words: ["retention", "delete old calls", "purge", "gdpr", "privacy"],
  },
  superOnly({ ...RECEPTION, label: "Danger zone", id: "danger-zone", words: ["delete", "remove", "erase"] }),
  superOnly({
    ...RECEPTION,
    label: "Clear history",
    section: "Danger zone",
    id: "danger-zone",
    words: ["erase calls", "wipe", "delete call logs"],
  }),
  superOnly({
    ...RECEPTION,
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
    label: "Couldn't answer",
    id: "couldnt-answer",
    words: ["unanswered questions", "gaps", "missing answers"],
  },

  // ---- Organisation → Contacts, Users, Usage
  whole(CONTACTS, ["phone book", "address book", "numbers", "dial out", "outside numbers", "speed dial"]),
  whole(USERS, ["people", "team", "accounts", "invite", "roles", "permissions", "viewers", "admins"]),
  whole(USAGE, ["minutes", "calls this month", "consumption", "billing"]),

  // ---- Platform (super admins)
  whole(ORGANISATIONS, ["tenants", "clients", "customers", "add organisation", "new organisation"]),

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

  // ---- You → My account (everyone)
  whole(ACCOUNT, ["profile", "my details", "me"], "You"),
  { ...ACCOUNT, label: "Profile", id: "profile", words: ["my details"] },
  { ...ACCOUNT, label: "Name", section: "Profile", id: "profile-name", words: ["my name", "full name"] },
  { ...ACCOUNT, label: "Phone", section: "Profile", id: "profile-phone", words: ["mobile", "telephone", "number"] },
  { ...ACCOUNT, label: "Change email", section: "Profile", id: "profile", words: ["email address", "sign-in email"] },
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
