import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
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
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors, charCount } from "@/features/users/form-errors";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatUaeNational } from "@/lib/phone";
import type { Contact } from "@/types/api";
import { contactApi, contactKeys } from "./api";

const NAME_MAX = 80;
const NAME_RULE = "Use letters, digits, spaces and . ' - & , ( ) only, up to 80 characters.";
const NUMBER_RULE = "Enter a UAE mobile or landline number, like 050 123 4567.";
/** DOM order, so the first server error focused is the first one on screen. */
const FIELDS = ["name", "number"] as const;

// Only what's sure to be wrong is checked here; the API decides what makes a UAE number, in its own words.
const contactSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter a name.")
    .refine((v) => charCount(v) <= NAME_MAX, NAME_RULE),
  number: z.string().trim().min(1, NUMBER_RULE),
});
type ContactValues = z.infer<typeof contactSchema>;

/** Add a contact (`contact` null) or edit one. The form mounts with the dialog, so it starts fresh each time. */
export function ContactDialog({
  open,
  onOpenChange,
  tenantId,
  contact,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  contact: Contact | null;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        <ContactForm key={contact?.id ?? "new"} tenantId={tenantId} contact={contact} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ContactForm({ tenantId, contact, onDone }: { tenantId: number; contact: Contact | null; onDone: () => void }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ContactValues>({
    resolver: zodResolver(contactSchema),
    mode: "onTouched",
    defaultValues: { name: contact?.name ?? "", number: contact ? formatUaeNational(contact.number) : "" },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (values: ContactValues) =>
      contact ? contactApi.update(tenantId, contact.id, values) : contactApi.create(tenantId, values),
    meta: { handlesErrors: true },
    onSuccess: (saved) => {
      toast.success(contact ? "Contact saved" : `${saved.name} added`);
      void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) });
      onDone();
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELDS));
        return;
      }
      // Deleted by someone else meanwhile: say so, and refresh the list behind the dialog.
      if (isStatus(error, 404)) {
        setFormError("This contact has been deleted. Close this and add it again if you still need it.");
        void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) });
        return;
      }
      setFormError(errorMessage(error)); // 409 "Up to 1,000 contacts.", and anything else, as the API says it
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const describe = (...parts: Array<string | false | undefined>) => parts.filter(Boolean).join(" ") || undefined;

  return (
    <form onSubmit={(event) => void onSubmit(event)} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{contact ? `Edit ${contact.name}` : "Add contact"}</DialogTitle>
        <DialogDescription>
          Keeva knows a caller from this number by this name, and staff can ask for it by name when they dial out.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.name}>
          <FieldLabel htmlFor={`${id}-name`}>Name</FieldLabel>
          <Input
            id={`${id}-name`}
            placeholder="e.g. Ahmed at Emaar"
            dir="auto"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!errors.name}
            aria-describedby={describe(`${id}-name-hint`, errors.name && `${id}-name-error`)}
            {...form.register("name")}
          />
          <FieldDescription id={`${id}-name-hint`}>What staff will say: a person, a company, or both.</FieldDescription>
          <FieldError id={`${id}-name-error`}>{errors.name?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.number}>
          <FieldLabel htmlFor={`${id}-number`}>Number</FieldLabel>
          <Input
            id={`${id}-number`}
            type="tel"
            inputMode="tel"
            placeholder="050 123 4567"
            autoComplete="off"
            spellCheck={false}
            className="font-mono"
            aria-invalid={!!errors.number}
            aria-describedby={describe(`${id}-number-hint`, errors.number && `${id}-number-error`)}
            {...form.register("number")}
          />
          <FieldDescription id={`${id}-number-hint`}>A UAE mobile or landline.</FieldDescription>
          <FieldError id={`${id}-number-error`}>{errors.number?.message}</FieldError>
        </Field>
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Saving…" : contact ? "Save changes" : "Add contact"}
        </Button>
      </DialogFooter>
    </form>
  );
}
