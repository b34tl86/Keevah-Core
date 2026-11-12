import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, errorMessage } from "@/lib/errors";
import { formatUaeNational } from "@/lib/phone";
import type { Contact } from "@/types/api";
import { contactApi, contactKeys } from "./api";

/** Two contacts for the same person: the one chosen here is folded into `contact` and deleted. */
export function MergeDialog({
  open,
  onOpenChange,
  tenantId,
  contact,
  contacts,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  contact: Contact | null;
  contacts: Contact[];
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        {contact && (
          <MergeForm
            key={contact.id}
            tenantId={tenantId}
            contact={contact}
            others={contacts.filter((c) => c.id !== contact.id)}
            onDone={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function MergeForm({
  tenantId,
  contact,
  others,
  onDone,
}: {
  tenantId: number;
  contact: Contact;
  others: Contact[];
  onDone: () => void;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const [otherId, setOtherId] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const other = others.find((c) => String(c.id) === otherId);

  const mutation = useMutation({
    mutationFn: (chosen: Contact) => contactApi.merge(tenantId, contact.id, chosen.id),
    meta: { handlesErrors: true },
    onSuccess: (_saved, chosen) => {
      toast.success(`${chosen.name} merged into ${contact.name}`);
      onDone();
    },
    onError: (error) => {
      const fieldError = error instanceof ApiError ? Object.values(error.fieldErrors)[0] : undefined;
      setFormError(fieldError ?? errorMessage(error));
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) }),
  });

  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setFormError(null);
        if (!other) {
          setFormError("Choose the contact to merge.");
          return;
        }
        mutation.mutate(other);
      }}
    >
      <DialogHeader>
        <DialogTitle>Merge into {contact.name}</DialogTitle>
        <DialogDescription>
          For two contacts that are the same person. {contact.name} keeps its name and number; the other contact&apos;s
          numbers, calls and dial-outs move to it, and the other contact is deleted.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <Field>
        <FieldLabel htmlFor={`${id}-other`}>Contact to merge</FieldLabel>
        <NativeSelect
          id={`${id}-other`}
          value={otherId}
          onChange={(event) => setOtherId(event.target.value)}
          aria-describedby={`${id}-other-hint`}
        >
          <option value="">Choose a contact</option>
          {others.map((c) => (
            <option key={c.id} value={String(c.id)}>
              {c.name} · {formatUaeNational(c.number)}
            </option>
          ))}
        </NativeSelect>
        <FieldDescription id={`${id}-other-hint`}>Keeva recognises calls from its numbers as {contact.name}.</FieldDescription>
      </Field>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Merging…" : "Merge"}
        </Button>
      </DialogFooter>
    </form>
  );
}
