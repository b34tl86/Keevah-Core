// Ask for help's conversation (#62), held in memory only: the panel keeps it while the About Keevah page is open.
import { useEffect, useRef, useState } from "react";
import { askGuide, askProblem, askRequest, isNoAccess, type AskAnswer, type Turn } from "./ask-api";

export interface Entry {
  id: number;
  question: string;
  state: "asking" | "answered" | "failed" | "stopped";
  answer?: AskAnswer;
  problem?: string;
}

/** The turns before the entry `id` (all of them without one): only questions that got an answer, with their answers. */
function turnsBefore(entries: Entry[], id?: number): Turn[] {
  const at = id === undefined ? -1 : entries.findIndex((e) => e.id === id);
  return entries
    .slice(0, at < 0 ? entries.length : at)
    .flatMap((e): Turn[] => (e.answer ? [{ role: "user", text: e.question }, { role: "assistant", text: e.answer.answer }] : []));
}

export function useConversation() {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [blocked, setBlocked] = useState(false);
  // The conversation as it is now, and whether asking is over: what a question reads, so a handler from an earlier
  // render (Enter pressed as an answer lands, before the next render) still sends the just-answered turn.
  const current = useRef<Entry[]>([]);
  const noAccess = useRef(false);
  const pending = useRef<AbortController | null>(null);
  const nextId = useRef(1);

  // Leaving the page stops a question on its way.
  useEffect(() => () => pending.current?.abort(), []);

  const commit = (next: Entry[]) => {
    current.current = next;
    setEntries(next);
  };

  /** Changes the entry `id`, if it is still there (New conversation may have cleared it). */
  const update = (id: number, change: Partial<Entry>) => {
    if (current.current.some((e) => e.id === id)) commit(current.current.map((e) => (e.id === id ? { ...e, ...change } : e)));
  };

  /** Asks `question`, or asks the entry `again` (by id) once more, in its place. One question at a time. */
  async function ask(question: string, again?: number) {
    const text = question.trim();
    if (!text || pending.current || noAccess.current) return;
    const body = askRequest(text, turnsBefore(current.current, again));
    const id = again ?? nextId.current++;
    const asked: Entry = { id, question: text, state: "asking" };
    commit(again !== undefined ? current.current.map((e) => (e.id === id ? asked : e)) : [...current.current, asked]);
    const controller = new AbortController();
    pending.current = controller;
    try {
      const answer = await askGuide(body, controller.signal);
      // Stopped as it arrived: the person asked not to have it.
      update(id, controller.signal.aborted ? { state: "stopped" } : { state: "answered", answer });
    } catch (error) {
      if (controller.signal.aborted) {
        update(id, { state: "stopped" });
      } else {
        // No access: say so once, under this question, and ask nothing more.
        if (isNoAccess(error)) {
          noAccess.current = true;
          setBlocked(true);
        }
        update(id, { state: "failed", problem: askProblem(error) });
      }
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  const stop = () => pending.current?.abort();

  const clear = () => {
    pending.current?.abort();
    pending.current = null;
    commit([]);
  };

  return { entries, asking: entries.some((e) => e.state === "asking"), blocked, ask, stop, clear };
}
