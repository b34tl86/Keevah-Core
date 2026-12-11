// The "Add someone" dialog (#57), loaded on first use: pick who (a colleague, a department, or an outside number) and
// Keeva rings them. A person who answers is brought into the call; the answer comes back as a toast.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import type { LiveCall } from "@/types/api";
import { addToMeeting, meetingChoicesQuery, type AddResult, type MeetingWho } from "./api";

type Kind = MeetingWho["kind"];

const KINDS: Array<{ kind: Kind; label: string }> = [
  { kind: "staff", label: "Colleague" },
  { kind: "department", label: "Department" },
  { kind: "outside", label: "Outside number" },
];

function announce({ result, label }: AddResult) {
  if (result === "added") toast.success(`${label} joined.`);
  else if (result === "no_answer") toast.info(`${label} didn't answer.`);
  else if (result === "declined") toast.info(`${label} said no.`);
  else toast.info("Your phone didn't answer, so nobody was added. Keeva is still with the caller.");
}

export default function AddSomeoneDialog({ call, onClose }: { call: LiveCall; onClose: () => void }) {
  const id = useId();
  const choices = useQuery(meetingChoicesQuery(call.tenant_id));
  const [kind, setKind] = useState<Kind>("staff");
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("");
  const [number, setNumber] = useState("");

  const add = useMutation({
    mutationFn: (who: MeetingWho) => addToMeeting(call, who),
    meta: { handlesErrors: true },
    onSuccess: (result) => {
      announce(result);
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const data = choices.data;
  const kinds = KINDS.filter((k) => k.kind !== "outside" || data?.outside);
  const who: MeetingWho | null =
    kind === "staff" ? (name ? { kind, name } : null) : kind === "department" ? (department ? { kind, department } : null) : number.trim() ? { kind, number: number.trim() } : null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (who && !add.isPending) add.mutate(who);
  };

  return (
    // While Keeva is ringing, closing would hide the only sign that something is happening.
    <Dialog open onOpenChange={(open) => !open && !add.isPending && onClose()}>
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
            <fieldset className="grid gap-2" disabled={add.isPending}>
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
                <NativeSelect id={`${id}-staff`} value={name} onChange={(e) => setName(e.target.value)} disabled={add.isPending} className="min-h-11">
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
                <NativeSelect id={`${id}-department`} value={department} onChange={(e) => setDepartment(e.target.value)} disabled={add.isPending} className="min-h-11">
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
                  disabled={add.isPending}
                />
              </Field>
            )}
            <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
              {add.isPending ? "Ringing. This can take a minute or two." : null}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" className="min-h-11" disabled={!who || add.isPending}>
                {add.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                {add.isPending ? "Calling…" : "Call them in"}
              </Button>
              <Button type="button" variant="outline" className="min-h-11" disabled={add.isPending} onClick={onClose}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
