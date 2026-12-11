// Ask for help (#62): questions about using Keevah, answered by Gemini from Keevah's manuals (POST /api/guide/ask).
// A side sheet on a computer and the whole screen below 768 px. Answers are plain text, shown as paragraphs with their
// numbered lines (steps) and bulleted lines (points) kept together as lists; nothing in them is read as HTML or turned
// into a link. The conversation (use-conversation.ts) stays while the panel is closed and goes when the person leaves
// the About Keevah page: nothing is written to the browser's storage.
//
// Phones: Enter sends (the keyboard's key says Send); a question is one paragraph, so there's no new-line key there.
import { ExternalLinkIcon, Loader2Icon, XIcon } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import type { Capability } from "@/lib/capabilities";
import { QUESTION_MAX, type AskAnswer } from "./ask-api";
import { visible } from "./content";
import { sectionPath } from "./guide-api";
import { isPage } from "./safe-href";
import { useConversation, type Entry } from "./use-conversation";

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
  const { entries, asking, blocked, ask, stop: stopAsking, clear } = useConversation();
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const newest = useRef<HTMLLIElement>(null);
  const suggestions = visible(SUGGESTIONS, me).slice(0, SUGGESTED);
  const left = QUESTION_MAX - draft.length;
  const counted = left <= COUNT_FROM;
  // The next question is typed while the last is answered; it goes once the answer is in.
  const waiting = asking && draft.trim() !== "";
  const describedBy = [counted && `${id}-count`, waiting && `${id}-wait`].filter(Boolean).join(" ") || undefined;

  // Keep the newest question in view as it's asked and answered, and on opening again: a long answer shows from its
  // question down.
  const last = entries.at(-1);
  useEffect(() => {
    if (open) newest.current?.scrollIntoView({ block: "nearest" });
  }, [open, last?.id, last?.state]);

  // The answer took the place of Stop while Stop had focus: back to the question box, before the dialog takes it.
  useLayoutEffect(() => {
    if (open && document.activeElement === document.body) input.current?.focus();
  }, [open, entries]);

  const send = (event?: FormEvent) => {
    event?.preventDefault();
    if (!draft.trim() || asking || blocked) return;
    void ask(draft);
    setDraft("");
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    // The Enter that confirms an input method's text is not a send (Safari says so only with keyCode 229).
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    send();
  };

  const stop = () => {
    stopAsking();
    input.current?.focus();
  };

  const retry = (entry: Entry) => {
    void ask(entry.question, entry.id);
    input.current?.focus();
  };

  const startOver = () => {
    clear();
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
        <SheetHeader className="gap-2 border-b px-4 py-3 md:gap-3 md:pe-3">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1 py-1.5 md:py-1">
              <SheetTitle className="text-lg font-semibold">Ask for help</SheetTitle>
              <p className="hidden text-sm text-muted-foreground md:block">Answers come from Keevah's manuals.</p>
            </div>
            {entries.length > 0 && !blocked && (
              <Button type="button" variant="ghost" size="sm" className={target} onClick={startOver}>
                New conversation
              </Button>
            )}
            <SheetClose asChild>
              <Button type="button" variant="ghost" size="icon-sm" className="-me-2 size-11 md:me-0 md:size-8" aria-label="Close">
                <XIcon aria-hidden="true" />
              </Button>
            </SheetClose>
          </div>
          {/* The dialog's description, so it's read once as the panel opens; always on screen, above the conversation. */}
          <SheetDescription
            role="note"
            className="rounded-lg border border-tone-warning-fg/30 bg-tone-warning-bg px-2.5 py-1.5 text-xs text-tone-warning-fg md:px-3 md:py-2 md:text-sm"
          >
            {NOTICE}
          </SheetDescription>
        </SheetHeader>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-3">
          {entries.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Ask how to do something in Keevah. Each answer says which part of the manuals it came from.
            </p>
          )}
          <ConversationLog>
            {entries.map((entry) => (
              <EntryItem
                key={entry.id}
                ref={entry === last ? newest : undefined}
                entry={entry}
                retry={blocked ? null : { disabled: asking, run: () => retry(entry) }}
                onStop={stop}
              />
            ))}
          </ConversationLog>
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
              disabled={blocked}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Ask a question about Keevah…"
              autoComplete="off"
              enterKeyHint="send"
              aria-describedby={describedBy}
              className="max-h-40 min-h-11 min-w-0 flex-1 resize-none md:min-h-9"
            />
            <Button type="submit" className={cn(target, "md:min-h-9")} disabled={asking || blocked || !draft.trim()}>
              Send
            </Button>
          </form>
          {waiting && (
            <p id={`${id}-wait`} className="mt-1 text-xs text-muted-foreground">
              Wait for the answer, then send.
            </p>
          )}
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

/**
 * The conversation, read out as it grows: each new question, Thinking…, answer or problem once (nothing in it is an
 * alert of its own). It is quiet for its first frame, so opening the panel again doesn't read out what was there.
 */
function ConversationLog({ children }: { children: ReactNode }) {
  const [live, setLive] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setLive(true));
    return () => cancelAnimationFrame(frame);
  }, []);
  return (
    <div role="log" aria-live={live ? "polite" : "off"} aria-label="Conversation">
      <ol className="space-y-4">{children}</ol>
    </div>
  );
}

function EntryItem({
  entry,
  retry,
  onStop,
  ref,
}: {
  entry: Entry;
  /** Try again, or null once asking is over (no access). */
  retry: { disabled: boolean; run: () => void } | null;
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
          <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">{entry.problem}</p>
          {retry && (
            <Button type="button" variant="outline" size="sm" className={target} disabled={retry.disabled} onClick={retry.run}>
              Try again
            </Button>
          )}
        </div>
      )}
      {entry.state === "stopped" && <p className="text-xs text-muted-foreground">Stopped.</p>}
    </li>
  );
}

/** A line that is a step ("1. ", "2) ") or a point ("- ", "• "); indented, it belongs to the line above. */
const LIST_LINE = /^(\s*)(\d{1,3}[.)]|[-•])\s+(.*)$/;

interface Line {
  marker: string;
  text: string;
}
type Item = Line & { sub: Line[] };
type Piece = { kind: "text"; line: string } | { kind: "list"; ordered: boolean; items: Item[] };

const isStep = (marker: string) => /^\d/.test(marker);

/** The answer's lines: each a paragraph; steps in one list, points in another, an indented line under the one above. */
function pieces(answer: string): Piece[] {
  const out: Piece[] = [];
  for (const raw of answer.split(/\r?\n/)) {
    if (!raw.trim()) continue;
    const found = LIST_LINE.exec(raw);
    if (!found) {
      out.push({ kind: "text", line: raw.trim() });
      continue;
    }
    const line = { marker: found[2]!, text: found[3]!.trim() };
    const previous = out.at(-1);
    if (found[1] && previous?.kind === "list") {
      previous.items.at(-1)!.sub.push(line);
    } else if (previous?.kind === "list" && previous.ordered === isStep(line.marker)) {
      previous.items.push({ ...line, sub: [] });
    } else {
      out.push({ kind: "list", ordered: isStep(line.marker), items: [{ ...line, sub: [] }] });
    }
  }
  return out;
}

function LineView({ line }: { line: Line }) {
  return (
    <span className="flex gap-1.5">
      {isStep(line.marker) ? (
        // The space keeps "1. Press" one phrase when it's read out or copied; the gap draws it.
        <span className="shrink-0 tabular-nums">{line.marker} </span>
      ) : (
        <span aria-hidden="true" className="shrink-0">
          •
        </span>
      )}
      <span className="min-w-0">{line.text}</span>
    </span>
  );
}

/** Steps or points. The markers are the answer's own, so the list draws none (role="list" keeps it a list for
 * Safari's screen reader). */
function LinesList({ ordered, children, className }: { ordered: boolean; children: ReactNode; className?: string }) {
  const List = ordered ? "ol" : "ul";
  return (
    <List role="list" className={cn("list-none space-y-1", className)}>
      {children}
    </List>
  );
}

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
          <LinesList key={i} ordered={piece.ordered}>
            {piece.items.map((item, j) => (
              <li key={j}>
                <LineView line={item} />
                {item.sub.length > 0 && (
                  <LinesList ordered={isStep(item.sub[0]!.marker)} className="ms-5 mt-1">
                    {item.sub.map((line, k) => (
                      <li key={k}>
                        <LineView line={line} />
                      </li>
                    ))}
                  </LinesList>
                )}
              </li>
            ))}
          </LinesList>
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
      {sources.length > 0 && <Sources sources={sources} />}
    </div>
  );
}

/** The manual's sections the answer came from, each to its page in the reading view, in a new tab: the conversation
 * lives only in this page's memory, so leaving the page would lose it (the page buttons above do leave it). The
 * reading view's link colour, which holds 4.5:1 on the answer's ground in every theme (an organisation's Brand doesn't
 * change it). */
function Sources({ sources }: { sources: AskAnswer["sources"] }) {
  return (
    <div className="border-t border-board-rule pt-2 text-xs">
      <p className="text-muted-foreground">From the manual:</p>
      {/* One 44 px row each on a phone; a wrapping line from 768 px. */}
      <ul className="flex flex-col md:flex-row md:flex-wrap md:gap-x-3">
        {sources.map((source) => {
          const to = sectionPath(source.anchor);
          return (
            <li key={source.anchor} className="min-w-0">
              {isPage(to) ? (
                <a
                  href={to}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`${source.title} (opens in a new tab)`}
                  className="inline-flex min-h-11 items-center gap-0.5 rounded-sm font-medium text-tone-info-fg underline underline-offset-4 outline-none hover:no-underline focus-visible:ring-3 focus-visible:ring-ring/50 md:min-h-6"
                >
                  {source.title}
                  <ExternalLinkIcon className="size-3 shrink-0" aria-hidden="true" />
                </a>
              ) : (
                <span className="inline-flex min-h-11 items-center md:min-h-6">{source.title}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
