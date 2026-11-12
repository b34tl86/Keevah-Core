// Words and figures for the Knowledge page. Kept out of the components so they can be shared and tested.
import { errorMessage, isStatus } from "@/lib/errors";
import { formatDate, parseUtc } from "@/lib/format";
import type { AskAnswer, Disposition, KnowledgeStatus, KnowledgeSummary } from "@/types/api";

export const MAX_DOCUMENT_BYTES = 20 * 1024 * 1024;
export const NOTE_MAX = 1_000;
export const QUESTION_MAX = 500;
export const TOO_LARGE = "Documents can be up to 20 MB.";
export const ASK_LIMITED = "That's 10 questions this minute: try again shortly.";

const numbers = new Intl.NumberFormat("en-GB");
export const formatCount = (n: number) => numbers.format(n);
/** Characters as the API counts them (code points, so an emoji is one). */
export const charCount = (text: string) => Array.from(text).length;

/** "1 document", "42 pages", "1,000 characters". */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${formatCount(n)} ${n === 1 ? one : many}`;
}

/** "a", "a and b", "a, b and c". */
export function listOf(parts: string[]): string {
  if (parts.length < 2) return parts.join("");
  return `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

/** "3 documents, 42 pages from 3 URL links and 6 notes"; kinds with nothing are left out. "" for nothing. */
export function holdings(summary: KnowledgeSummary): string {
  const parts: string[] = [];
  if (summary.documents) parts.push(plural(summary.documents, "document"));
  if (summary.links) parts.push(`${plural(summary.pages, "page")} from ${plural(summary.links, "URL link")}`);
  if (summary.notes) parts.push(plural(summary.notes, "note"));
  return listOf(parts);
}

/** "just now", "5 minutes ago", "2 hours ago", then "on 23 Oct 2026". */
export function sinceText(value: string | null, now: number): string | null {
  const at = parseUtc(value);
  if (!at) return null;
  const minutes = Math.floor((now - at.getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${plural(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${plural(hours, "hour")} ago`;
  return `on ${formatDate(value)}`;
}

/** "today", "yesterday" or "on 22 Oct 2026", in the display time zone. */
export function dayText(value: string, now: number): string {
  const day = formatDate(value);
  if (day === formatDate(new Date(now).toISOString())) return "today";
  if (day === formatDate(new Date(now - 86_400_000).toISOString())) return "yesterday";
  return `on ${day}`;
}

export type StateTone = "success" | "warning" | "danger" | "neutral";

/** The status word for a document, link or note. A link being re-read keeps its old content but says Reading…. */
export function stateOf(item: { status: KnowledgeStatus; is_reading?: boolean }): { label: string; tone: StateTone } {
  if (item.is_reading || item.status === "reading") return { label: "Reading…", tone: "neutral" };
  if (item.status === "ready") return { label: "Ready", tone: "success" };
  if (item.status === "partial") return { label: "Read with gaps", tone: "warning" };
  return { label: "Couldn't read", tone: "danger" };
}

const OUTCOMES: Record<Disposition, string> = {
  transferred: "put through to staff",
  voicemail: "message taken",
  completed: "call continued",
  abandoned: "caller hung up",
  blocked: "caller blocked",
};

/** "Asked 3 times · last on 22 Oct 2026 · put through to staff". */
export function askedLine(q: { times_asked: number; last_asked_at: string; last_outcome: Disposition | null }, now: number) {
  const outcome = q.last_outcome ? OUTCOMES[q.last_outcome] : null;
  return [`Asked ${q.times_asked === 1 ? "once" : `${formatCount(q.times_asked)} times`}`, `last ${dayText(q.last_asked_at, now)}`, outcome]
    .filter(Boolean)
    .join(" · ");
}

/** "640 KB", "2.4 MB". */
export function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${formatCount(Math.max(1, Math.round(bytes / 1024)))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** "https://acme.ae/products/" -> "acme.ae/products". */
export const bareUrl = (url: string) => url.replace(/^https?:\/\//i, "").replace(/\/$/, "");

/** Only web addresses become links; anything else is shown as text. */
export const isWebAddress = (url: string | null): url is string => !!url && /^https?:\/\//i.test(url);

/** What the admin typed, with https:// added when they left the scheme off ("acme.ae" -> "https://acme.ae"). */
export function withScheme(text: string): string {
  const value = text.trim();
  if (!value || /^[a-z][a-z\d+.-]*:\/\//i.test(value)) return value;
  return `https://${value}`;
}

/** Where an answer came from: "X-Series catalogue 2026.pdf, page 14", "acme.ae/products/x200" or "a note". */
export function sourceLabel(source: AskAnswer["sources"][number]): string {
  if (source.kind === "note") return "a note";
  if (source.kind === "link") return bareUrl(source.locator || source.title);
  return source.locator ? `${source.title}, ${source.locator}` : source.title;
}

/** The distinct "From …" lines of an answer, in the order given. */
export function answerSources(answer: AskAnswer): string[] {
  return [...new Set(answer.sources.map((s) => `From ${sourceLabel(s)}`))];
}

/** 1400 -> "1.4". */
export const seconds = (ms: number) => (Math.max(0, ms) / 1000).toFixed(1);

/** The message to show where an action failed: a field's own error when the API names one. */
export function failureText(error: unknown, field?: string): string {
  if (isStatus(error, 413)) return TOO_LARGE; // a proxy's 413 page carries no message of its own
  const fieldError = field && error && typeof error === "object" && "fieldErrors" in error
    ? (error.fieldErrors as Record<string, string>)[field]
    : undefined;
  return fieldError ?? errorMessage(error);
}

/** "the receptionist stops…" at the start of a sentence: "The receptionist stops…". */
export const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/**
 * The department an unanswered sales question is offered to, chosen as the telephony server does
 * (`pick_sales_department`): over the sorted names, one that is "sales" on its own, else one with "sales" as a whole
 * word ("Sales & Marketing"), else one containing it ("Presales"). null when there is none.
 */
export function pickSalesDepartment(departments: Record<string, string>): string | null {
  const names = Object.keys(departments).sort();
  return (
    names.find((n) => n.trim().toLowerCase() === "sales") ??
    names.find((n) => n.toLowerCase().match(/[a-z0-9]+/g)?.includes("sales")) ??
    names.find((n) => n.toLowerCase().includes("sales")) ??
    null
  );
}

/** What decides where a sales question the receptionist can't answer goes. */
export interface SalesRoute {
  department: string | null;
  fallback: boolean;
  hours: boolean;
}

export function salesRoute(tenant: {
  department_extensions?: Record<string, string> | null;
  ai_fallback_extension?: string | null;
  opening_hours?: Record<string, unknown> | null;
}): SalesRoute {
  return {
    department: pickSalesDepartment(tenant.department_extensions ?? {}),
    fallback: !!tenant.ai_fallback_extension?.trim(),
    hours: !!tenant.opening_hours && Object.keys(tenant.opening_hours).length > 0,
  };
}

/** What a caller would be offered when Ask Keevah finds nothing. */
export function salesAdvice({ department, fallback }: SalesRoute): string {
  if (department) return `A caller asking this would be offered ${department}.`;
  if (fallback) return "A caller asking this would be told they can press 0 for a colleague.";
  return "A caller asking this would be offered to leave a message.";
}

/** The "How it answers" rule for a sales question it can't answer. */
export function salesRule({ department, fallback, hours }: SalesRoute): string {
  const after = hours ? ", or a message outside opening hours" : "";
  if (department) return `A sales question it can't answer goes to ${department}${hours ? ", or becomes a message outside opening hours" : ""}.`;
  if (fallback) return `A sales question it can't answer is offered a colleague (press 0)${after}.`;
  return "A sales question it can't answer becomes a message.";
}
