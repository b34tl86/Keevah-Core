import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState } from "react";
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
import { useCan } from "@/lib/capabilities";
import { ApiError, errorMessage } from "@/lib/errors";
import {
  SHARE_MAX,
  callLogKeys,
  STAFF_EMAIL_CHANGED,
  shareCall,
  shareRecipientsQuery,
  shareStaffRecipientsQuery,
  type SharePart,
  type ShareRecipient,
  type ShareStaffRecipient,
  type ShareStaffRecipients,
  type StaffHiddenReason,
} from "./api";
import { MemberPicker } from "./MemberPicker";

const PARTS: { key: SharePart; label: string; hint: string }[] = [
  { key: "details", label: "Caller details", hint: "Name, company, phone number, callback number and reference." },
  { key: "summary", label: "Summary", hint: "What the call was about, action items and any voicemail." },
  { key: "transcript", label: "Transcript", hint: "Everything said on the call." },
];

const sentLine = (sent: string[]) => (sent.length === 1 ? `Sent to ${sent[0]}` : `Sent to ${sent.length} people`);

/** Why staff-directory people weren't listed, in the order the line names them. */
const LEFT_OUT: ReadonlyArray<readonly [StaffHiddenReason, string]> = [
  ["no_email", "no email address"],
  ["domain", "an address at a domain no Owner or Admin signs in with"],
  ["public", "a personal address (Gmail, Outlook…)"],
  ["not_ascii", "an address with accented or non-Latin letters"],
  ["member", "already a member, so listed under Members"],
];

/** One line on who from the staff directory isn't listed and why, by the organisation's setting; none when nobody was
 * left out. */
function leftOutLine(staff: ShareStaffRecipients | undefined): string | undefined {
  if (!staff) return undefined;
  if (staff.mode === "off") return "Emailing calls to the staff directory is turned off.";
  const reasons = LEFT_OUT.filter(([key]) => staff.hidden[key] > 0);
  const total = reasons.reduce((n, [key]) => n + staff.hidden[key], 0);
  if (total === 0) return undefined;
  if (total === 1) return `1 staff person isn't listed: ${reasons[0]![1]}.`;
  return `${total} staff aren't listed: ${reasons.map(([key, words]) => `${words} (${staff.hidden[key]})`).join(", ")}.`;
}

/** Picker ids: one list holds both kinds of people. */
const memberPick = (p: ShareRecipient) => `member:${p.user_id}`;
const staffPick = (p: Pick<ShareStaffRecipient, "key">) => `staff:${p.key}`;

/** Staff-directory people have no Keevah account, so no transcript can go to them unless the organisation allows it. */
const notMembersHint = (names: string[]) =>
  names.length === 1
    ? `${names[0]} isn't a Keevah member, so they can't be sent a transcript.`
    : `${names.join(", ")} aren't Keevah members, so they can't be sent a transcript.`;

/**
 * Emails this call to members of its organisation and people on its staff directory. The server takes members'
 * addresses from their accounts and staff addresses from its own staff list (which of them, the organisation's
 * setting decides: nobody, its own domains, or everyone), and sends over an encrypted connection only. Mounted inside
 * DialogContent, so it starts fresh.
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
  const can = useCan();
  const recipients = useQuery(shareRecipientsQuery(callId));
  // Optional: if the staff list won't load, the members can still be picked.
  const staffRecipients = useQuery(shareStaffRecipientsQuery(callId));
  const [picked, setPicked] = useState<string[]>([]);
  const [parts, setParts] = useState<Record<SharePart, boolean>>({ details: true, summary: true, transcript: false });
  const [problem, setProblem] = useState<string | null>(null);

  const people = useMemo(() => recipients.data ?? [], [recipients.data]);
  const staff = useMemo(() => staffRecipients.data?.people ?? [], [staffRecipients.data]);
  const leftOut = leftOutLine(staffRecipients.data);
  const staffOff = staffRecipients.data?.mode === "off";
  const groups = useMemo(
    () => [
      { label: "Members", people: people.map((p) => ({ id: memberPick(p), name: p.name, email: p.email })) },
      { label: "Staff directory", people: staff.map((p) => ({ id: staffPick(p), name: p.name, email: p.email })) },
    ],
    [people, staff],
  );
  // In the order they were picked.
  const chosen = picked.flatMap((pick) => people.find((p) => memberPick(p) === pick) ?? []);
  const chosenStaff = picked.flatMap((pick) => staff.find((p) => staffPick(p) === pick) ?? []);
  const blocked = chosen.filter((p) => !p.can_read_transcripts);
  // Staff-directory people rule the transcript out unless the organisation lets it go to them.
  const staffBlocked = staffRecipients.data?.transcripts === true ? [] : chosenStaff;
  // Only someone who reads transcripts can send one (the server refuses with 403 too).
  const mayRead = can("calls.transcripts");
  const transcript = mayRead && parts.transcript && blocked.length === 0 && staffBlocked.length === 0;
  const nothing = !parts.details && !parts.summary && !transcript;
  const loading = recipients.isPending || staffRecipients.isPending;

  const queryClient = useQueryClient();
  const send = useMutation({
    mutationFn: (body: Parameters<typeof shareCall>[1]) => shareCall(callId, body),
    meta: { handlesErrors: true },
    onSuccess: ({ sent, failed }) => {
      const line = failed[0]
        ? `${sentLine(sent)}. Not sent to ${failed.map((f) => f.email).join(", ")}: ${failed[0].reason}`
        : sentLine(sent);
      if (failed.length) toast.warning(line);
      else toast.success(line);
      onSent(line);
    },
    onError: async (error, body) => {
      setProblem(errorMessage(error));
      if (!(error instanceof ApiError && error.code === STAFF_EMAIL_CHANGED)) return;
      // Untick whoever's address changed, so Send can't go to an address the sender hasn't seen: they're picked again
      // from the list, which shows it as it is now. Everyone else stays picked. If the list won't load, untick them all.
      const fresh = await staffRecipients.refetch();
      const now = new Map((fresh.isSuccess ? fresh.data.people : []).map((p) => [p.key, p.email]));
      const changed = new Set(body.staff.filter((s) => now.get(s.key) !== s.email).map(staffPick));
      setPicked((current) => current.filter((pick) => !changed.has(pick)));
    },
    // Failed sends write lines too.
    onSettled: () => queryClient.invalidateQueries({ queryKey: callLogKeys.deliveries(callId) }),
  });

  return (
    <form
      className="grid gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        setProblem(null);
        const count = chosen.length + chosenStaff.length;
        if (!count) return setProblem("Choose at least one person.");
        if (count > SHARE_MAX) return setProblem(`Choose up to ${SHARE_MAX} people.`);
        if (nothing) return setProblem("Choose at least one part of the call to send.");
        send.mutate({
          user_ids: chosen.map((p) => p.user_id),
          // The address shown is a check only: the server sends to its own staff list's address, or says it changed.
          staff: chosenStaff.map((p) => ({ key: p.key, email: p.email })),
          ...parts,
          transcript,
        });
      }}
    >
      <DialogHeader>
        <DialogTitle>Email this call to a member</DialogTitle>
        <DialogDescription>
          {staffOff
            ? "Only members of this organisation can receive it. Each person gets their own email, at the address on their Keevah account."
            : "Only members of this organisation and people on its staff directory can receive it. Each person gets their own email, at the address on their Keevah account or in the staff directory."}
        </DialogDescription>
      </DialogHeader>

      <div className="grid gap-2">
        <FieldLabel id={`${id}-send-to`}>Send to</FieldLabel>
        {loading ? (
          <div className="grid gap-2" aria-label="Loading members">
            <Skeleton className="h-6 w-2/3" />
            <Skeleton className="h-6 w-1/2" />
          </div>
        ) : recipients.isError ? (
          <ErrorState error={recipients.error} onRetry={() => void recipients.refetch()} />
        ) : people.length === 0 ? ( // no members, so no domain a staff address could be at either
          <p className="text-sm text-muted-foreground">This organisation has no members who can sign in yet.</p>
        ) : (
          <MemberPicker
            groups={groups}
            picked={picked}
            onChange={setPicked}
            labelId={`${id}-send-to`}
            note={leftOut}
          />
        )}
        {!loading && staffRecipients.isError && (
          <p className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
            <span>Staff-directory people couldn't be loaded.</span>
            <Button
              type="button"
              variant="link"
              className="h-11 px-0 sm:h-auto"
              disabled={staffRecipients.isFetching}
              onClick={() => void staffRecipients.refetch()}
            >
              Try again
            </Button>
          </p>
        )}
      </div>

      <FieldSet>
        <FieldLegend variant="label">Include</FieldLegend>
        {PARTS.map((part) => {
          const box = `${id}-${part.key}`;
          const off = part.key === "transcript" && (!mayRead || blocked.length > 0 || staffBlocked.length > 0);
          const why = !mayRead ? ["You can't read transcripts, so you can't send one."] : [
            ...(staffBlocked.length ? [notMembersHint(staffBlocked.map((p) => p.name))] : []),
            ...(blocked.length ? [`${blocked.map((p) => p.name).join(", ")} can't read transcripts, so it can't be included.`] : []),
          ];
          const hint = off ? why.join(" ") : part.hint;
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
        <Button type="submit" disabled={send.isPending || loading}>
          {send.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Send email
        </Button>
      </DialogFooter>
    </form>
  );
}
