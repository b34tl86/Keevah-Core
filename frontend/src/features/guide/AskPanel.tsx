// Ask for help (#62): questions about using Keevah, answered by Gemini from Keevah's manuals (POST /api/guide/ask).
// A side sheet on a computer and the whole screen below 768 px. Answers are plain text, shown as paragraphs with their
// numbered lines kept together; nothing in them is read as HTML or turned into a link. The conversation lives in this
// component's memory, so it stays while the panel is closed and goes when the person leaves the About Keevah page:
// nothing is written to the browser's storage.
import { Loader2Icon, XIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent, type RefObject } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import type { Capability } from "@/lib/capabilities";
import { askGuide, askProblem, askRequest, QUESTION_MAX, type AskAnswer, type Turn } from "./ask-api";
import { visible } from "./content";
import { sectionPath } from "./guide-api";

const NOTICE =
  "Your question is sent to Google's Gemini to answer. Don't type caller names, phone numbers or other personal details.";

/** Offered on an empty conversation, each only to someone who can use what it's about; the last two to anyone. */
const SUGGESTIONS: { text: string; cap?: Capability }[] = [
  { text: "How do I add a staff member?", cap: "settings.staff" },
  { text: "How do I email a call to a colleague?", cap: "calls.resend_email" },
  { text: "How do I change the theme?" },
  { text: "How do I change my password?" },
];
const SUGGESTED = 3;
/** The counter shows from this many characters left. */
const COUNT_FROM = 100;

/** 44 px on a phone (the panel is the whole screen below 768 px), the usual size from there up. */
const target = "min-h-11 md:min-h-8";

interface Entry {
  id: number;
  question: string;
  state: "asking" | "answered" | "failed" | "stopped";
  answer?: AskAnswer;
  problem?: string;
}

/** The turns before `entry` (all of them without one): only questions that got an answer, with their answers. */
function turnsBefore(entries: Entry[], entry?: Entry): Turn[] {
  const end = entry ? entries.indexOf(entry) : entries.length;
  return entries
    .slice(0, end)
    .flatMap((e): Turn[] => (e.answer ? [{ role: "user", text: e.question }, { role: "assistant", text: e.answer.answer }] : []));
}

export function AskPanel({
  open,
  onOpenChange,
  returnFocusTo,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The button that opened it, which has focus again when it closes. */
  returnFocusTo: RefObject<HTMLElement | null>;
}) {
  const me = useUser();
  const id = useId();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const pending = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const newest = useRef<HTMLLIElement>(null);
  const asking = entries.some((e) => e.state === "asking");
  const suggestions = visible(SUGGESTIONS, me).slice(0, SUGGESTED);
  const left = QUESTION_MAX - draft.length;
  const counted = left <= COUNT_FROM;

  // Leaving the page stops a question on its way.
  useEffect(() => () => pending.current?.abort(), []);

  // Keep the newest question in view as it's asked and answered, and on opening again: a long answer shows from its
  // question down.
  const last = entries.at(-1);
  useEffect(() => {
    if (open) newest.current?.scrollIntoView({ block: "nearest" });
  }, [open, last?.id, last?.state]);

  const update = (entryId: number, change: Partial<Entry>) =>
    setEntries((list) => list.map((e) => (e.id === entryId ? { ...e, ...change } : e)));

  async function ask(question: string, again?: Entry) {
    const text = question.trim();
    if (!text || pending.current) return;
    const body = askRequest(text, turnsBefore(entries, again));
    const entryId = again?.id ?? nextId.current++;
    const asked: Entry = { id: entryId, question: text, state: "asking" };
    setEntries((list) => (again ? list.map((e) => (e.id === entryId ? asked : e)) : [...list, asked]));
    const controller = new AbortController();
    pending.current = controller;
    try {
      update(entryId, { state: "answered", answer: await askGuide(body, controller.signal) });
    } catch (error) {
      update(entryId, controller.signal.aborted ? { state: "stopped" } : { state: "failed", problem: askProblem(error) });
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  const send = (event?: FormEvent) => {
    event?.preventDefault();
    if (!draft.trim() || pending.current) return;
    void ask(draft);
    setDraft("");
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send();
  };

  const stop = () => {
    pending.current?.abort();
    input.current?.focus();
  };

  const retry = (entry: Entry) => {
    void ask(entry.question, entry);
    input.current?.focus();
  };

  const startOver = () => {
    pending.current?.abort();
    pending.current = null;
    setEntries([]);
    input.current?.focus();
  };

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        showCloseButton={false}
        className="gap-0 data-[side=right]:w-full data-[side=right]:max-md:border-l-0 data-[side=right]:sm:max-w-none data-[side=right]:md:max-w-md"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          input.current?.focus();
        }}
        onCloseAutoFocus={(event) => {
          const button = returnFocusTo.current;
          if (!button?.isConnected) return; // gone with a permission: let Radix decide
          event.preventDefault();
          button.focus();
        }}
      >
        <SheetHeader className="flex-row items-start gap-2 border-b py-3 pe-2 md:pe-3">
          <div className="min-w-0 flex-1 py-1">
            <SheetTitle className="text-lg font-semibold">Ask for help</SheetTitle>
            <SheetDescription>Answers come from Keevah's manuals.</SheetDescription>
          </div>
          {entries.length > 0 && (
            <Button type="button" variant="ghost" size="sm" className={target} onClick={startOver}>
              New conversation
            </Button>
          )}
          <SheetClose asChild>
            <Button type="button" variant="ghost" size="icon-sm" className="size-11 md:size-8" aria-label="Close">
              <XIcon aria-hidden="true" />
            </Button>
          </SheetClose>
        </SheetHeader>

        <p
          id={`${id}-notice`}
          role="note"
          className="mx-4 mt-3 rounded-lg border border-tone-warning-border bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg"
        >
          {NOTICE}
        </p>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-3">
          {entries.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Ask how to do something in Keevah. Each answer says which part of the manuals it came from.
            </p>
          )}
          {/* Announces each question, Thinking… and the answer as they arrive. */}
          <div role="log" aria-live="polite" aria-label="Conversation">
            <ol className="space-y-4">
              {entries.map((entry) => (
                <EntryItem
                  key={entry.id}
                  ref={entry === last ? newest : undefined}
                  entry={entry}
                  canRetry={!asking}
                  onRetry={() => retry(entry)}
                  onStop={stop}
                />
              ))}
            </ol>
          </div>
        </div>

        <div className="border-t px-4 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))]">
          {entries.length === 0 && suggestions.length > 0 && (
            <ul aria-label="Suggested questions" className="mb-3 flex flex-wrap gap-2">
              {suggestions.map((s) => (
                <li key={s.text} className="min-w-0">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className={cn(target, "h-auto max-w-full rounded-full px-3 text-start whitespace-normal")}
                    onClick={() => {
                      void ask(s.text);
                      input.current?.focus(); // the suggestions go with the first question
                    }}
                  >
                    {s.text}
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={send} className="flex items-end gap-2">
            <Label htmlFor={`${id}-question`} className="sr-only">
              Your question
            </Label>
            <Textarea
              ref={input}
              id={`${id}-question`}
              rows={1}
              value={draft}
              maxLength={QUESTION_MAX}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Ask a question about Keevah…"
              autoComplete="off"
              aria-describedby={cn(`${id}-notice`, counted && `${id}-count`)}
              className="max-h-40 min-h-11 min-w-0 flex-1 resize-none md:min-h-9"
            />
            <Button type="submit" className={cn(target, "md:min-h-9")} disabled={asking || !draft.trim()}>
              Send
            </Button>
          </form>
          {counted && (
            <p id={`${id}-count`} className={cn("mt-1 text-xs tabular-nums", left === 0 ? "text-tone-danger-fg" : "text-muted-foreground")}>
              {left === 1 ? "1 character left" : `${left} characters left`}
            </p>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function EntryItem({
  entry,
  canRetry,
  onRetry,
  onStop,
  ref,
}: {
  entry: Entry;
  canRetry: boolean;
  onRetry: () => void;
  onStop: () => void;
  ref?: RefObject<HTMLLIElement | null>;
}) {
  return (
    <li ref={ref} className="space-y-2">
      <p className="ms-auto w-fit max-w-[85%] rounded-lg bg-primary px-3 py-2 text-sm whitespace-pre-wrap text-primary-foreground [overflow-wrap:anywhere]">
        <span className="sr-only">You asked: </span>
        <span>{entry.question}</span>
      </p>
      {entry.state === "asking" && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <span className="inline-flex items-center gap-2">
            <Loader2Icon aria-hidden="true" className="size-4 animate-spin" />
            Thinking…
          </span>
          <Button type="button" variant="outline" size="sm" className={target} onClick={onStop}>
            Stop
          </Button>
        </div>
      )}
      {entry.state === "answered" && entry.answer && <AnswerView answer={entry.answer} />}
      {entry.state === "failed" && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-tone-danger-bg px-3 py-2 text-sm text-tone-danger-fg">
          <p role="alert" className="min-w-0 flex-1 [overflow-wrap:anywhere]">
            {entry.problem}
          </p>
          <Button type="button" variant="outline" size="sm" className={target} disabled={!canRetry} onClick={onRetry}>
            Try again
          </Button>
        </div>
      )}
      {entry.state === "stopped" && <p className="text-xs text-muted-foreground">Stopped.</p>}
    </li>
  );
}

/** A line that starts a step or a point: "1. ", "2) ", "- ". */
const LIST_LINE = /^(\s*)(\d{1,3}[.)]|[-•])\s+(.*)$/;

type Piece = { kind: "text"; line: string } | { kind: "list"; lines: { indent: boolean; marker: string; text: string }[] };

/** The answer's lines: each a paragraph, and the lines of a list (numbered steps, points) kept together. */
function pieces(answer: string): Piece[] {
  const out: Piece[] = [];
  for (const raw of answer.split(/\r?\n/)) {
    if (!raw.trim()) continue;
    const item = LIST_LINE.exec(raw);
    if (!item) {
      out.push({ kind: "text", line: raw.trim() });
      continue;
    }
    const line = { indent: item[1]!.length > 0, marker: item[2]!, text: item[3]!.trim() };
    const previous = out.at(-1);
    if (previous?.kind === "list") previous.lines.push(line);
    else out.push({ kind: "list", lines: [line] });
  }
  return out;
}

/** Only the dashboard's own pages ("/settings/staff"), never another site. */
const isPage = (to: string) => /^\/(?![/\\])/.test(to);

function AnswerView({ answer }: { answer: AskAnswer }) {
  const links = answer.links.filter((l) => isPage(l.to));
  const sources = answer.grounded ? answer.sources : [];
  return (
    <div className="me-auto max-w-[92%] space-y-2 rounded-lg bg-muted px-3 py-2.5 text-sm [overflow-wrap:anywhere]">
      <p className="sr-only">Answer:</p>
      {pieces(answer.answer).map((piece, i) =>
        piece.kind === "text" ? (
          <p key={i}>{piece.line}</p>
        ) : (
          // The numbers are the answer's own, so the list draws none.
          <ol key={i} role="list" className="list-none space-y-1">
            {piece.lines.map((line, j) => (
              <li key={j} className={cn("flex gap-1.5", line.indent && "ms-5")}>
                {/^\d/.test(line.marker) ? (
                  // The space keeps "1. Press" one phrase when it's read out or copied; the gap draws it.
                  <span className="shrink-0 tabular-nums">{line.marker} </span>
                ) : (
                  <span aria-hidden="true" className="shrink-0">
                    •
                  </span>
                )}
                <span className="min-w-0">{line.text}</span>
              </li>
            ))}
          </ol>
        ),
      )}
      {answer.truncated && <p className="text-muted-foreground italic">The answer was cut short; ask a narrower question.</p>}
      {links.length > 0 && (
        <ul className="flex flex-wrap gap-2 pt-1">
          {links.map((link) => (
            <li key={link.to} className="min-w-0">
              <Button asChild variant="outline" size="sm" className={cn(target, "h-auto max-w-full whitespace-normal text-primary")}>
                <Link to={link.to}>{link.label}</Link>
              </Button>
            </li>
          ))}
        </ul>
      )}
      {sources.length > 0 && (
        <div className="border-t border-board-rule pt-2 text-xs">
          <p className="text-muted-foreground">From the manual:</p>
          {/* One 44 px row each on a phone; a wrapping line from 768 px. */}
          <ul className="flex flex-col md:flex-row md:flex-wrap md:gap-x-3">
            {sources.map((source) => (
              <li key={source.anchor} className="min-w-0">
                <Link
                  to={sectionPath(source.anchor)}
                  className="inline-flex min-h-11 items-center rounded-sm font-medium text-primary underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-3 focus-visible:ring-ring/50 md:min-h-6"
                >
                  {source.title}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
