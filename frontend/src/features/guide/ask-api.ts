// Ask for help (#62): one question at a time to POST /api/guide/ask, with the conversation so far. Nothing about a
// conversation is kept anywhere: the panel holds it in memory while the About Keevah page is open.
import { request } from "@/lib/api";
import { ApiError } from "@/lib/errors";

/** backend/schemas/guide.py MAX_QUESTION. */
export const QUESTION_MAX = 500;
/** The turns sent with a question (MAX_TURNS), each cut to the part the model reads (guide_ask.TURN_CHARS). */
export const HISTORY_TURNS = 6;
export const TURN_CHARS = 1500;
/** backend/routers/guide.py MAX_BODY: a bigger request is refused unread (413). */
export const BODY_MAX = 40_960;
/** The server waits up to 5 s for a free slot, then up to 20 s for Gemini. */
const ASK_TIMEOUT_MS = 30_000;

export interface Turn {
  role: "user" | "assistant";
  text: string;
}

export interface AskRequest {
  question: string;
  history: Turn[];
}

/** A manual section the answer came from, read at /about/guide/<anchor>. */
export interface AskSource {
  title: string;
  anchor: string;
}

/** A dashboard page the person can open: "Open Staff directory", "/settings/staff". */
export interface AskLink {
  label: string;
  to: string;
}

export interface AskAnswer {
  /** Plain text: paragraphs and numbered lines, never HTML or Markdown. */
  answer: string;
  sources: AskSource[];
  links: AskLink[];
  /** False when the manuals don't cover the question: there are no sources then. */
  grounded: boolean;
  /** The model ran out of room and the answer stops short. */
  truncated: boolean;
}

export const ASK_PROBLEMS = {
  noKey: "AI help isn't set up. Ask your administrator to add a Gemini key in Settings → AI models.",
  limited: "You've asked a lot of questions. Try again in a few minutes.",
  busy: "Help is busy right now. Try again in a moment.",
  tooLong: "That conversation is too long to send. Start a new conversation.",
  unavailable: "Help isn't available right now. Try again in a moment.",
  noAccess: "You don't have access to Ask for help.",
} as const;

/** The first `n` characters, counted as the server counts them (code points), so an emoji is never cut in half. */
const first = (text: string, n: number) => Array.from(text).slice(0, n).join("");

const size = (body: AskRequest) => new TextEncoder().encode(JSON.stringify(body)).length;

/** The turns from the first question on: a history never starts with an answer. */
const fromQuestion = (turns: Turn[]) => {
  const at = turns.findIndex((turn) => turn.role === "user");
  return at < 0 ? [] : turns.slice(at);
};

/**
 * What a question sends: the question trimmed, and the last HISTORY_TURNS turns before it, each cut to its first
 * TURN_CHARS characters, starting at a question. In another script a character can take 3 bytes, and a control
 * character 6 in JSON, so while the request would be over BODY_MAX (in bytes) the oldest question goes, with its answer.
 */
export function askRequest(question: string, earlier: readonly Turn[]): AskRequest {
  const body: AskRequest = {
    question: question.trim(),
    history: fromQuestion(
      earlier
        .slice(-HISTORY_TURNS)
        .map((turn) => ({ role: turn.role, text: first(turn.text.trim(), TURN_CHARS).trim() }))
        .filter((turn) => turn.text),
    ),
  };
  while (body.history.length > 0 && size(body) > BODY_MAX) {
    body.history = fromQuestion(body.history.slice(body.history[1]?.role === "assistant" ? 2 : 1));
  }
  return body;
}

export function askGuide(body: AskRequest, signal?: AbortSignal): Promise<AskAnswer> {
  return request<AskAnswer>("/api/guide/ask", { method: "POST", body, signal, timeoutMs: ASK_TIMEOUT_MS });
}

/** A 403: the person can't use Ask for help (any more). Asking again won't help. */
export const isNoAccess = (error: unknown) => error instanceof ApiError && error.status === 403;

/** What the panel says when a question gets no answer. Gemini down or slow, no connection and anything unexpected
 * are all "not available right now". */
export function askProblem(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409 && error.code === "no_key") return ASK_PROBLEMS.noKey;
    // The server's own limit on questions with Gemini at once says "busy"; the person's hourly limit says nothing.
    if (error.status === 429) return error.code === "busy" ? ASK_PROBLEMS.busy : ASK_PROBLEMS.limited;
    if (error.status === 413) return ASK_PROBLEMS.tooLong;
    if (error.status === 403) return ASK_PROBLEMS.noAccess;
  }
  return ASK_PROBLEMS.unavailable;
}
