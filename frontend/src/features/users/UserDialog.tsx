// Add an operator (`account` null) or change an account's sign-in details (operators only). An organisation's
// people are invited, and their roles changed, from its Members page.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useConfirm } from "@/components/common/confirm";
import { PasswordChecklist } from "@/components/common/PasswordChecklist";
import { PasswordInput } from "@/components/common/PasswordInput";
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
import { ApiError, errorMessage } from "@/lib/errors";
import { normalisePhone, PHONE_HINT, phoneField, phoneForField } from "@/lib/phone";
import type { Account, AccountUpdate, OperatorCreate } from "@/types/api";
import { accountApi, userKeys } from "./api";
import { applyFieldErrors, charCount } from "./form-errors";
import { passwordError } from "./password";

/** DOM order, so the first server error focused is the first one on screen. */
const FIELD_ORDER = ["full_name", "email", "phone", "password"] as const;

/** Mirrors backend/schemas/user.py (OperatorCreate / AccountUpdate). */
function accountSchema(editing: boolean) {
  return z.object({
    full_name: z
      .string()
      .trim()
      .min(1, "Enter their full name.")
      .refine((v) => charCount(v) <= 200, "Use 200 characters or fewer."),
    email: z
      .string()
      .trim()
      .min(1, "Enter their email address.")
      .max(254, "Use 254 characters or fewer.")
      .email("Enter a valid email address."),
    phone: phoneField,
    password: z.string().superRefine((value, ctx) => {
      if (!value) {
        if (!editing) ctx.addIssue({ code: "custom", message: "Set a password for them." });
        return;
      }
      const problem = passwordError(value);
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
  });
}
type Values = z.output<ReturnType<typeof accountSchema>>;

/** The server's email-clash detail, with or without its full stop. */
function isEmailClash(detail: string) {
  return /already (exists|has a keevah account)/i.test(detail) || /email already/i.test(detail);
}

export function UserDialog({
  open,
  onOpenChange,
  account,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  account: Account | null;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
        <AccountForm key={account?.id ?? "new"} account={account} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function AccountForm({ account, onDone }: { account: Account | null; onDone: () => void }) {
  const editing = account !== null;
  const queryClient = useQueryClient();
  const id = useId();
  const ids = { name: `${id}-name`, email: `${id}-email`, phone: `${id}-phone`, password: `${id}-password` };
  const [formError, setFormError] = useState<string | null>(null);

  const form = useForm<z.input<ReturnType<typeof accountSchema>>, unknown, Values>({
    resolver: zodResolver(accountSchema(editing)),
    mode: "onTouched",
    defaultValues: {
      full_name: account?.full_name ?? "",
      email: account?.email ?? "",
      phone: phoneForField(account?.phone),
      password: "",
    },
  });
  const { errors } = form.formState;
  const password = useWatch({ control: form.control, name: "password" });

  const mutation = useMutation({
    mutationFn: (values: Values) => (account ? accountApi.update(account.id, toUpdateBody(values, account)) : accountApi.create(toCreateBody(values))),
    meta: { handlesErrors: true },
    onSuccess: () => {
      toast.success(editing ? "Changes saved" : "Operator added");
      void queryClient.invalidateQueries({ queryKey: userKeys.all });
      onDone();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409 && isEmailClash(error.message)) {
        form.setError("email", { type: "server", message: error.message });
        form.setFocus("email");
        return;
      }
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELD_ORDER));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const describe = (...parts: Array<string | false | undefined>) => parts.filter(Boolean).join(" ") || undefined;
  const showRules = !editing || password.length > 0;

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{account ? `Edit ${account.full_name}` : "Add an operator"}</DialogTitle>
        <DialogDescription>
          {account
            ? "Their name, email, phone or password, wherever they use Keevah."
            : "Operators run Keevah for every organisation. They can sign in as soon as you save: share the password securely."}
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.full_name}>
          <FieldLabel htmlFor={ids.name}>Full name</FieldLabel>
          <Input
            id={ids.name}
            autoComplete="off"
            aria-invalid={!!errors.full_name}
            aria-describedby={describe(errors.full_name && `${ids.name}-error`)}
            {...form.register("full_name")}
          />
          <FieldError id={`${ids.name}-error`}>{errors.full_name?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.email}>
          <FieldLabel htmlFor={ids.email}>Email</FieldLabel>
          <Input
            id={ids.email}
            type="email"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!errors.email}
            aria-describedby={describe(editing && `${ids.email}-hint`, errors.email && `${ids.email}-error`)}
            {...form.register("email")}
          />
          {editing && (
            <FieldDescription id={`${ids.email}-hint`}>Changing it signs them out everywhere: it&apos;s how they sign in.</FieldDescription>
          )}
          <FieldError id={`${ids.email}-error`}>{errors.email?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.phone}>
          <FieldLabel htmlFor={ids.phone}>
            Phone <span className="font-normal text-muted-foreground">(optional)</span>
          </FieldLabel>
          <Input
            id={ids.phone}
            type="tel"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={!!errors.phone}
            aria-describedby={describe(`${ids.phone}-hint`, errors.phone && `${ids.phone}-error`)}
            {...form.register("phone")}
          />
          <FieldDescription id={`${ids.phone}-hint`}>{PHONE_HINT}</FieldDescription>
          <FieldError id={`${ids.phone}-error`}>{errors.phone?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.password}>
          <FieldLabel htmlFor={ids.password}>{editing ? "New password" : "Password"}</FieldLabel>
          <PasswordInput
            id={ids.password}
            autoComplete="new-password"
            aria-invalid={!!errors.password}
            aria-describedby={describe(
              editing && `${ids.password}-hint`,
              showRules && `${ids.password}-rules`,
              errors.password && `${ids.password}-error`,
            )}
            {...form.register("password")}
          />
          {editing && <FieldDescription id={`${ids.password}-hint`}>Leave blank to keep the current password.</FieldDescription>}
          {showRules && <PasswordChecklist id={`${ids.password}-rules`} value={password} invalid={!!errors.password} />}
          <FieldError id={`${ids.password}-error`}>{errors.password?.message}</FieldError>
        </Field>

        {account && (
          <TwoStepRow account={account} onError={(error) => setFormError(errorMessage(error))} onStart={() => setFormError(null)} />
        )}
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Add operator"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Their two-step sign-in, with a reset for someone who lost their phone. It happens at once, so it asks first. */
function TwoStepRow({ account, onStart, onError }: { account: Account; onStart: () => void; onError: (error: unknown) => void }) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const statusId = useId();
  const status = useRef<HTMLParagraphElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // The dialog holds a snapshot of the account, so the row keeps its own copy of the setting.
  const [on, setOn] = useState(account.two_step_enabled);

  const reset = useMutation({
    mutationFn: () => accountApi.resetTwoStep(account.id),
    meta: { handlesErrors: true },
    onSuccess: () => {
      setOn(false);
      toast.success(`Two-step sign-in reset for ${account.full_name}.`);
      void queryClient.invalidateQueries({ queryKey: userKeys.all });
      setTimeout(() => status.current?.focus(), 0);
    },
    onError,
  });

  const onReset = async () => {
    if (reset.isPending) return;
    const ok = await confirm({
      title: `Reset two-step sign-in for ${account.full_name}?`,
      description:
        "Use this if they lost their phone and recovery codes. They'll be signed out everywhere, and set it up again at their next sign-in if it's required.",
      confirmLabel: "Reset",
      destructive: true,
    });
    setTimeout(() => {
      if (button.current?.isConnected) button.current.focus();
    }, 0);
    if (!ok) return;
    onStart();
    reset.mutate();
  };

  return (
    <div className="flex min-h-8 items-center justify-between gap-3 border-t pt-4">
      <p id={statusId} ref={status} tabIndex={-1} className="text-sm outline-none">
        {`Two-step sign-in: ${on ? "On" : "Off"}`}
      </p>
      {on && (
        <Button
          ref={button}
          type="button"
          variant="outline"
          size="sm"
          aria-disabled={reset.isPending}
          className="aria-disabled:opacity-50"
          aria-describedby={statusId}
          onClick={() => void onReset()}
        >
          {reset.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {reset.isPending ? "Resetting…" : "Reset"}
        </Button>
      )}
    </div>
  );
}

function toCreateBody(values: Values): OperatorCreate {
  return { email: values.email, full_name: values.full_name, password: values.password, phone: normalisePhone(values.phone) ?? null };
}

function toUpdateBody(values: Values, account: Account): AccountUpdate {
  const body: AccountUpdate = { full_name: values.full_name, phone: normalisePhone(values.phone) ?? null };
  // A new address signs them out everywhere, so only send it when it really changed (the API stores it lowercased).
  if (values.email.toLowerCase() !== account.email.toLowerCase()) body.email = values.email;
  if (values.password) body.password = values.password;
  return body;
}
