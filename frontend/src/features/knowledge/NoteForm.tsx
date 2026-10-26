import { TriangleAlertIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { charCount, formatCount, NOTE_MAX } from "./format";

/**
 * Writing or editing one note, in place. Answering a caller's question shows that question above the box. The
 * counter isn't a live region (it would speak on every key); the box points at it, so it is heard on focus.
 */
export function NoteForm({
  initial = "",
  question,
  saving,
  error,
  onSave,
  onCancel,
}: {
  initial?: string;
  /** The caller's question this note answers. */
  question?: string;
  saving: boolean;
  /** The API's refusal, shown under the box. */
  error?: string | null;
  onSave: (text: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const count = charCount(text);
  const over = count > NOTE_MAX;
  const shown = problem ?? error ?? null;

  useEffect(() => {
    box.current?.focus();
  }, []);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const value = text.trim();
    const next = !value ? "Write the note first." : over ? `Shorten the note to ${formatCount(NOTE_MAX)} characters or fewer.` : null;
    setProblem(next);
    if (next) box.current?.focus();
    else onSave(value);
  };

  return (
    <form onSubmit={onSubmit} noValidate className="w-full space-y-2">
      {question && (
        <div className="space-y-0.5">
          <p className="text-xs text-muted-foreground">A caller asked</p>
          <p className="font-medium [overflow-wrap:anywhere]">{`“${question}”`}</p>
        </div>
      )}
      <Label htmlFor={`${id}-text`}>Note</Label>
      <Textarea
        ref={box}
        id={`${id}-text`}
        rows={3}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (problem) setProblem(null);
        }}
        aria-invalid={shown ? true : undefined}
        aria-describedby={`${shown ? `${id}-problem ` : ""}${id}-count`}
        className="max-w-prose"
      />
      <div className="flex max-w-prose flex-wrap items-start justify-between gap-x-4 gap-y-1">
        {shown ? (
          <p id={`${id}-problem`} role="alert" className="text-sm text-destructive">
            {shown}
          </p>
        ) : (
          <span />
        )}
        <p
          id={`${id}-count`}
          className={cn("ml-auto text-right text-xs text-muted-foreground tabular-nums", over && "font-medium text-destructive")}
        >
          {over && <TriangleAlertIcon className="mr-1 inline-block size-3.5 align-[-0.15em]" aria-hidden="true" />}
          {formatCount(count)} / {formatCount(NOTE_MAX)} characters
          {over && <> ({formatCount(count - NOTE_MAX)} over the limit)</>}
        </p>
      </div>
      <div className="flex gap-2">
        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save note"}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
