// The "Add someone" dialog (#57), loaded on first use: pick who (a colleague, a department, or an outside number) and
// Keeva rings them. A person who answers is brought into the call; the answer comes back as a toast.
import { useQuery } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import type { LiveCall } from "@/types/api";
import { meetingChoicesQuery, type MeetingAdd, type MeetingWho } from "./api";

type Kind = MeetingWho["kind"];

const KINDS: Array<{ kind: Kind; label: string }> = [
  { kind: "staff", label: "Colleague" },
  { kind: "department", label: "Department" },
  { kind: "outside", label: "Outside number" },
];

export default function AddSomeoneDialog({
  call,
  meeting,
  pending,
  onAdd,
  onClose,
}: {
  call: Pick<LiveCall, "tenant_id">;
  /** The call is already a meeting; otherwise Keeva rings the person's own phone first. */
  meeting: boolean;
  /** An add for this call is in flight; it lives outside this dialog, so closing doesn't stop it. */
  pending: boolean;
  onAdd: (who: MeetingAdd) => void;
  onClose: () => void;
}) {
  const id = useId();
  const choices = useQuery(meetingChoicesQuery(call.tenant_id));
  const [kind, setKind] = useState<Kind>("staff");
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [number, setNumber] = useState("");
  const [notes, setNotes] = useState(false);

  const data = choices.data;
  const kinds = KINDS.filter((k) => k.kind !== "outside" || data?.outside);
  const who: MeetingWho | null =
    kind === "staff" ? (name ? { kind, name } : null) : kind === "department" ? (department ? { kind, department } : null) : number.trim() ? { kind, number: number.trim() } : null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (who && !pending) onAdd(notes && !meeting ? { ...who, notes: true } : who);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add someone</DialogTitle>
          <DialogDescription>Keeva rings them and brings them into this call. The caller stays on the line.</DialogDescription>
        </DialogHeader>
        {choices.isPending ? (
          <div role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
            <Spinner aria-hidden="true" />
            Loading…
          </div>
        ) : (
          <form onSubmit={submit} noValidate className="grid gap-4">
            <fieldset className="grid gap-2" disabled={pending}>
              <legend className="sr-only">Who to add</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {kinds.map((k) => (
                  <label key={k.kind} className="flex min-h-11 items-center gap-2 text-sm">
                    <input type="radio" name={`${id}-kind`} value={k.kind} checked={kind === k.kind} onChange={() => setKind(k.kind)} />
                    {k.label}
                  </label>
                ))}
              </div>
            </fieldset>
            {kind === "staff" && (
              <Field>
                <FieldLabel htmlFor={`${id}-staff`}>Which colleague</FieldLabel>
                <NativeSelect id={`${id}-staff`} value={name} onChange={(e) => setName(e.target.value)} disabled={pending} className="min-h-11">
                  <option value="">Choose a colleague</option>
                  {(data?.staff ?? []).map((s) => (
                    <option key={s.name} value={s.name}>
                      {s.department ? `${s.name} (${s.department})` : s.name}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            {kind === "department" && (
              <Field>
                <FieldLabel htmlFor={`${id}-department`}>Which department</FieldLabel>
                <NativeSelect id={`${id}-department`} value={department} onChange={(e) => setDepartment(e.target.value)} disabled={pending} className="min-h-11">
                  <option value="">Choose a department</option>
                  {(data?.departments ?? []).map((d) => (
                    <option key={d.key} value={d.key}>
                      {d.name}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            {kind === "outside" && (
              <Field>
                <FieldLabel htmlFor={`${id}-number`}>Phone number</FieldLabel>
                <Input
                  id={`${id}-number`}
                  type="tel"
                  inputMode="tel"
                  autoComplete="off"
                  className="min-h-11"
                  value={number}
                  onChange={(e) => setNumber(e.target.value)}
                  disabled={pending}
                />
              </Field>
            )}
            {!meeting && (
              <label className="flex min-h-11 items-center gap-2 text-sm">
                <input type="checkbox" checked={notes} disabled={pending} onChange={(e) => setNotes(e.target.checked)} />
                Take notes
              </label>
            )}
            <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
              {pending
                ? `${meeting ? "Ringing." : "Answer your phone first; then Keeva rings the person you chose."} This can take a minute or two. You can close this; Keeva will tell you how it went.`
                : null}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" className="min-h-11" disabled={!who || pending}>
                {pending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                {pending ? "Calling…" : "Call them in"}
              </Button>
              <Button type="button" variant="outline" className="min-h-11" onClick={onClose}>
                {pending ? "Close" : "Cancel"}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
