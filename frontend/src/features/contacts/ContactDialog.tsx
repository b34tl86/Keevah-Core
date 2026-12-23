import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Controller, useFieldArray, useForm, useWatch } from "react-hook-form";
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
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { Spinner } from "@/components/ui/spinner";
import { Trash2Icon } from "lucide-react";
import { applyFieldErrors, charCount } from "@/features/users/form-errors";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatUaeNational } from "@/lib/phone";
import type { Contact, ContactInput, NumberLabel } from "@/types/api";
import { contactApi, contactKeys } from "./api";
import { NUMBER_LABELS } from "./labels";
import { SAY_AS_RULE, SayItButton, sayAsProblem } from "./SayItButton";

const NAME_MAX = 80;
const NAME_RULE = "Use letters, digits, spaces and . ' - & , ( ) only, up to 80 characters.";
const NUMBER_RULE = "Enter a UAE mobile or landline number, like 050 123 4567.";
const MAX_OTHER_NUMBERS = 4;
const LABELS = Object.keys(NUMBER_LABELS) as NumberLabel[];
/** DOM order, so the first server error focused is the first one on screen. */
const FIELDS = [
  "name",
  "number",
  "say_as",
  "company",
  "job_title",
  "email",
  ...Array.from({ length: MAX_OTHER_NUMBERS }, (_, i) => `other_numbers.${i}.number` as const),
  "notes",
] as const;
/** The API reports an other number as `other_numbers.<i>`; the input is its `number`. */
const toFormKeys = (errors: Record<string, string>) =>
  Object.fromEntries(Object.entries(errors).map(([key, message]) => [key.replace(/^(other_numbers\.\d+)$/, "$1.number"), message]));

// Only what's sure to be wrong is checked here; the API decides what makes a UAE number, in its own words.
const contactSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter a name.")
    .refine((v) => charCount(v) <= NAME_MAX, NAME_RULE),
  number: z.string().trim().min(1, NUMBER_RULE),
  say_as: z.string().refine((v) => !sayAsProblem(v), SAY_AS_RULE),
  company: z.string(),
  job_title: z.string(),
  email: z.string(),
  other_numbers: z.array(z.object({ number: z.string().trim().min(1, NUMBER_RULE), label: z.enum(["mobile", "office", "home", "other"]) })),
  notes: z.string(),
  kept: z.boolean(),
  shared_number: z.boolean(),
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
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg" onCloseAutoFocus={onCloseAutoFocus}>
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
    defaultValues: {
      name: contact?.name ?? "",
      number: contact ? formatUaeNational(contact.number) : "",
      say_as: contact?.say_as ?? "",
      company: contact?.company ?? "",
      job_title: contact?.job_title ?? "",
      email: contact?.email ?? "",
      other_numbers: (contact?.other_numbers ?? []).map((n) => ({ number: formatUaeNational(n.number), label: n.label })),
      notes: contact?.notes ?? "",
      kept: contact?.kept ?? true,
      shared_number: contact?.shared_number ?? false,
    },
  });
  const others = useFieldArray({ control: form.control, name: "other_numbers" });
  const sayAs = useWatch({ control: form.control, name: "say_as" });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (values: ContactValues) => {
      // Every field the dialog shows is sent: on an edit, one left out would stay as it was.
      const blank = (v: string) => v.trim() || null;
      const body: ContactInput = {
        name: values.name,
        number: values.number,
        say_as: blank(values.say_as),
        company: blank(values.company),
        job_title: blank(values.job_title),
        email: blank(values.email),
        other_numbers: values.other_numbers,
        notes: blank(values.notes),
        kept: values.kept,
        ...(values.shared_number !== (contact?.shared_number ?? false) ? { shared_number: values.shared_number } : {}),
      };
      return contact ? contactApi.update(tenantId, contact.id, body) : contactApi.create(tenantId, body);
    },
    meta: { handlesErrors: true },
    onSuccess: (saved) => {
      toast.success(contact ? "Contact saved" : `${saved.name} added`);
      void queryClient.invalidateQueries({ queryKey: contactKeys.list(tenantId) });
      onDone();
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, toFormKeys(error.fieldErrors), FIELDS));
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

        <Field data-invalid={!!errors.say_as}>
          <FieldLabel htmlFor={`${id}-say`}>How to say it</FieldLabel>
          <div className="flex items-start gap-2">
            <Input
              id={`${id}-say`}
              className="min-w-0 flex-1"
              placeholder="e.g. Yohann"
              dir="auto"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={!!errors.say_as}
              aria-describedby={describe(`${id}-say-hint`, errors.say_as && `${id}-say-error`)}
              {...form.register("say_as")}
            />
            <SayItButton tenantId={tenantId} text={sayAs} />
          </div>
          <FieldDescription id={`${id}-say-hint`}>
            Only if the name isn't said the way it's written, for example Yohann for Johann. Keeva uses it on calls; it's never shown as the name.
          </FieldDescription>
          <FieldError id={`${id}-say-error`}>{errors.say_as?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.company}>
          <FieldLabel htmlFor={`${id}-company`}>Company</FieldLabel>
          <Input id={`${id}-company`} dir="auto" autoComplete="off" aria-invalid={!!errors.company} aria-describedby={describe(errors.company && `${id}-company-error`)} {...form.register("company")} />
          <FieldError id={`${id}-company-error`}>{errors.company?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.job_title}>
          <FieldLabel htmlFor={`${id}-job`}>Job title</FieldLabel>
          <Input id={`${id}-job`} dir="auto" autoComplete="off" aria-invalid={!!errors.job_title} aria-describedby={describe(errors.job_title && `${id}-job-error`)} {...form.register("job_title")} />
          <FieldError id={`${id}-job-error`}>{errors.job_title?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.email}>
          <FieldLabel htmlFor={`${id}-email`}>Email</FieldLabel>
          <Input id={`${id}-email`} type="email" autoComplete="off" spellCheck={false} aria-invalid={!!errors.email} aria-describedby={describe(errors.email && `${id}-email-error`)} {...form.register("email")} />
          <FieldError id={`${id}-email-error`}>{errors.email?.message}</FieldError>
        </Field>

        <Field>
          <FieldLabel>Other numbers</FieldLabel>
          {others.fields.map((field, i) => {
            const error = errors.other_numbers?.[i]?.number?.message;
            return (
              <div key={field.id} className="grid gap-1">
                <div className="flex items-center gap-2">
                  <Input
                    type="tel"
                    inputMode="tel"
                    aria-label={`Other number ${i + 1}`}
                    placeholder="050 123 4567"
                    autoComplete="off"
                    spellCheck={false}
                    className="min-w-0 flex-1 font-mono"
                    aria-invalid={!!error}
                    aria-describedby={error ? `${id}-other-${i}-error` : undefined}
                    {...form.register(`other_numbers.${i}.number`)}
                  />
                  <NativeSelect aria-label={`Label for other number ${i + 1}`} className="w-24 shrink-0" {...form.register(`other_numbers.${i}.label`)}>
                    {LABELS.map((label) => (
                      <option key={label} value={label}>
                        {NUMBER_LABELS[label]}
                      </option>
                    ))}
                  </NativeSelect>
                  <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove other number ${i + 1}`} onClick={() => others.remove(i)}>
                    <Trash2Icon aria-hidden="true" />
                  </Button>
                </div>
                <FieldError id={`${id}-other-${i}-error`}>{error}</FieldError>
              </div>
            );
          })}
          {others.fields.length < MAX_OTHER_NUMBERS && (
            <Button type="button" variant="outline" size="sm" className="justify-self-start" onClick={() => others.append({ number: "", label: "mobile" })}>
              Add a number
            </Button>
          )}
        </Field>

        <Field data-invalid={!!errors.notes}>
          <FieldLabel htmlFor={`${id}-notes`}>Notes</FieldLabel>
          <Textarea id={`${id}-notes`} dir="auto" aria-invalid={!!errors.notes} aria-describedby={describe(`${id}-notes-hint`, errors.notes && `${id}-notes-error`)} {...form.register("notes")} />
          <FieldDescription id={`${id}-notes-hint`}>Staff only, never said to callers.</FieldDescription>
          <FieldError id={`${id}-notes-error`}>{errors.notes?.message}</FieldError>
        </Field>

        <Field orientation="horizontal" className="items-start gap-3">
          <Controller
            control={form.control}
            name="kept"
            render={({ field }) => (
              <Checkbox id={`${id}-kept`} className="mt-0.5" checked={field.value} onCheckedChange={(v) => field.onChange(v === true)} />
            )}
          />
          <div className="grid gap-0.5">
            <FieldLabel htmlFor={`${id}-kept`} className="cursor-pointer">
              Keep permanently
            </FieldLabel>
            <FieldDescription>
              {contact && contact.source !== "call"
                ? "The retention period never removes this contact, kept or not."
                : "The retention period never removes a kept contact."}
            </FieldDescription>
          </div>
        </Field>

        <Field orientation="horizontal" className="items-start gap-3">
          <Controller
            control={form.control}
            name="shared_number"
            render={({ field }) => (
              <Checkbox id={`${id}-shared`} className="mt-0.5" checked={field.value} onCheckedChange={(v) => field.onChange(v === true)} />
            )}
          />
          <div className="grid gap-0.5">
            <FieldLabel htmlFor={`${id}-shared`} className="cursor-pointer">
              Shared number
            </FieldLabel>
            <FieldDescription>
              When on, Keeva asks who is calling instead of greeting by name (on automatically for landlines).
            </FieldDescription>
            {contact?.shared_names && contact.shared_names.length > 0 && (
              <p className="mt-1 text-xs text-muted-foreground">
                Callers seen on this line: {contact.shared_names.map((e) => e.name).join(", ")}
              </p>
            )}
          </div>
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
