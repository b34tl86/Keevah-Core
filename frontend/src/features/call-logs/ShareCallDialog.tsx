import { useMutation, useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { shareCall, shareRecipientsQuery, type SharePart, type ShareRecipient } from "./api";

const PARTS: { key: SharePart; label: string; hint: string }[] = [
  { key: "details", label: "Caller details", hint: "Name, company, phone number, callback number and reference." },
  { key: "summary", label: "Summary", hint: "What the call was about, action items and any voicemail." },
  { key: "transcript", label: "Transcript", hint: "Everything said on the call." },
];

const sentLine = (sent: string[]) => (sent.length === 1 ? `Sent to ${sent[0]}` : `Sent to ${sent.length} people`);

/**
 * Emails this call to members of its organisation. Only members can be picked: the server takes their addresses
 * from their accounts and sends over an encrypted connection only. Mounted inside DialogContent, so it starts fresh.
 */
export function ShareCallDialog({
  callId,
  open,
  onOpenChange,
  onSent,
}: {
  callId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSent: (line: string) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <ShareCallForm
          callId={callId}
          onSent={(line) => {
            onOpenChange(false);
            onSent(line);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function ShareCallForm({ callId, onSent }: { callId: number; onSent: (line: string) => void }) {
  const id = useId();
  const recipients = useQuery(shareRecipientsQuery(callId));
  const [picked, setPicked] = useState<number[]>([]);
  const [parts, setParts] = useState<Record<SharePart, boolean>>({ details: true, summary: true, transcript: false });
  const [problem, setProblem] = useState<string | null>(null);

  const people = recipients.data ?? [];
  const chosen = people.filter((p) => picked.includes(p.user_id));
  const blocked = chosen.filter((p) => !p.can_read_transcripts);
  const transcript = parts.transcript && blocked.length === 0;
  const nothing = !parts.details && !parts.summary && !transcript;

  const send = useMutation({
    mutationFn: () => shareCall(callId, { user_ids: picked, ...parts, transcript }),
    meta: { handlesErrors: true },
    onSuccess: ({ sent, failed }) => {
      const line = failed[0]
        ? `${sentLine(sent)}. Not sent to ${failed.map((f) => f.email).join(", ")}: ${failed[0].reason}`
        : sentLine(sent);
      if (failed.length) toast.warning(line);
      else toast.success(line);
      onSent(line);
    },
    onError: (error) => setProblem(errorMessage(error)),
  });

  const toggle = (person: ShareRecipient, on: boolean) =>
    setPicked((now) => (on ? [...now, person.user_id] : now.filter((uid) => uid !== person.user_id)));

  return (
    <form
      className="grid gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        setProblem(null);
        if (!picked.length) return setProblem("Choose at least one person.");
        if (nothing) return setProblem("Choose at least one part of the call to send.");
        send.mutate();
      }}
    >
      <DialogHeader>
        <DialogTitle>Email this call to a member</DialogTitle>
        <DialogDescription>
          Only members of this organisation can receive it. Each person gets their own email, at the address on their
          Keevah account.
        </DialogDescription>
      </DialogHeader>

      <FieldSet>
        <FieldLegend variant="label">Send to</FieldLegend>
        {recipients.isPending ? (
          <div className="grid gap-2" aria-label="Loading members">
            <Skeleton className="h-6 w-2/3" />
            <Skeleton className="h-6 w-1/2" />
          </div>
        ) : recipients.isError ? (
          <ErrorState error={recipients.error} onRetry={() => void recipients.refetch()} />
        ) : people.length === 0 ? (
          <p className="text-sm text-muted-foreground">This organisation has no members who can sign in yet.</p>
        ) : (
          <ul className="grid max-h-56 gap-2 overflow-y-auto">
            {people.map((person) => {
              const box = `${id}-member-${person.user_id}`;
              return (
                <li key={person.user_id}>
                  <Field orientation="horizontal" className="items-start gap-3">
                    <Checkbox
                      id={box}
                      className="mt-0.5"
                      checked={picked.includes(person.user_id)}
                      onCheckedChange={(checked) => toggle(person, checked === true)}
                    />
                    <FieldLabel htmlFor={box} className="grid cursor-pointer gap-0 font-normal">
                      <span className="font-medium">{person.name}</span>
                      <span className="text-sm text-muted-foreground break-all">{person.email}</span>
                    </FieldLabel>
                  </Field>
                </li>
              );
            })}
          </ul>
        )}
      </FieldSet>

      <FieldSet>
        <FieldLegend variant="label">Include</FieldLegend>
        {PARTS.map((part) => {
          const box = `${id}-${part.key}`;
          const off = part.key === "transcript" && blocked.length > 0;
          const hint = off
            ? `${blocked.map((p) => p.name).join(", ")} can't read transcripts, so it can't be included.`
            : part.hint;
          return (
            <Field key={part.key} orientation="horizontal" className="items-start gap-3" data-disabled={off || undefined}>
              <Checkbox
                id={box}
                className="mt-0.5"
                disabled={off}
                checked={part.key === "transcript" ? transcript : parts[part.key]}
                aria-describedby={`${box}-hint`}
                onCheckedChange={(checked) => setParts((now) => ({ ...now, [part.key]: checked === true }))}
              />
              <div className="grid gap-1">
                <FieldLabel htmlFor={box} className="cursor-pointer">
                  {part.label}
                </FieldLabel>
                <FieldDescription id={`${box}-hint`}>{hint}</FieldDescription>
              </div>
            </Field>
          );
        })}
      </FieldSet>

      <FormError message={problem} />

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={send.isPending || recipients.isPending}>
          {send.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Send email
        </Button>
      </DialogFooter>
    </form>
  );
}
