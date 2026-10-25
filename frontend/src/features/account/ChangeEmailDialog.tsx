import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { fetchMe, ME_KEY } from "@/auth/auth";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { isSixDigits, keepFieldFocus } from "@/lib/codes";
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
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import type { Me } from "@/types/api";
import { accountApi, accountKeys } from "./api";
import { CurrentPasswordField } from "./ConfirmWithCodeDialog";

const CHANGED = "Email address changed. Other devices have been signed out.";

/**
 * Change your own email: the new address and your password, then (when an email server is set up)
 * the 6-digit code sent to the new address. Mounted inside DialogContent, so it starts fresh each time.
 */
export function ChangeEmailDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <ChangeEmailFlow onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ChangeEmailFlow({ onDone }: { onDone: () => void }) {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [step, setStep] = useState<"request" | "confirm">("request");

  const finish = (me: Me | null | undefined) => {
    if (me) queryClient.setQueryData(ME_KEY, me);
    else void queryClient.invalidateQueries({ queryKey: ME_KEY });
    void queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
    void queryClient.invalidateQueries({ queryKey: accountKeys.activity });
    onDone();
    toast.success(CHANGED);
  };

  return step === "request" ? (
    <RequestStep
      defaultEmail={email}
      onCodeSent={(address) => {
        setEmail(address);
        setStep("confirm");
      }}
      onChanged={finish}
    />
  ) : (
    <ConfirmStep email={email} onBack={() => setStep("request")} onConfirmed={finish} />
  );
}

const requestSchema = z.object({
  new_email: z
    .string()
    .trim()
    .min(1, "Enter your new email address.")
    .max(254, "Use 254 characters or fewer.")
    .email("Enter a valid email address."),
  current_password: z.string().min(1, "Enter your current password."),
});
type RequestInput = z.input<typeof requestSchema>;
type RequestValues = z.output<typeof requestSchema>;
const REQUEST_FIELDS = ["new_email", "current_password"] as const;

function RequestStep({
  defaultEmail,
  onCodeSent,
  onChanged,
}: {
  defaultEmail: string;
  onCodeSent: (email: string) => void;
  onChanged: (me: Me | null | undefined) => void;
}) {
  const id = useId();
  const emailId = `${id}-email`;
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<RequestInput, unknown, RequestValues>({
    resolver: zodResolver(requestSchema),
    mode: "onTouched",
    defaultValues: { new_email: defaultEmail, current_password: "" },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: async (v: RequestValues) => {
      const { status } = await accountApi.requestEmailChange(v);
      // "changed": no email server, so it's done. Fetch the new Me so the header shows the new address.
      const me = status === "changed" ? await fetchMe().catch(() => undefined) : undefined;
      return { status, me };
    },
    meta: { handlesErrors: true },
    onSuccess: ({ status, me }, values) => {
      if (status === "code_sent") onCodeSent(values.new_email.toLowerCase());
      else onChanged(me);
    },
    onError: (error) => {
      if (isStatus(error, 400) || isStatus(error, 409)) {
        // 400 is a wrong password or the address you already have; 409 is someone else's address.
        const field = isStatus(error, 400) && /password/i.test(errorMessage(error)) ? "current_password" : "new_email";
        form.setError(field, { type: "server", message: errorMessage(error) });
        form.setFocus(field);
      } else if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, REQUEST_FIELDS));
      } else {
        // 429: a code was sent a moment ago, or too many tries. 502: the email couldn't be sent.
        setFormError(errorMessage(error));
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Change email address</DialogTitle>
        <DialogDescription>
          You&apos;ll sign in with the new address. Changing it signs you out everywhere except this browser.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.new_email}>
          <FieldLabel htmlFor={emailId}>New email address</FieldLabel>
          <Input
            id={emailId}
            type="email"
            autoComplete="email"
            spellCheck={false}
            aria-invalid={!!errors.new_email}
            aria-describedby={errors.new_email ? `${emailId}-error` : undefined}
            {...form.register("new_email")}
          />
          <FieldError id={`${emailId}-error`}>{errors.new_email?.message}</FieldError>
        </Field>

        <CurrentPasswordField
          id={`${id}-password`}
          error={errors.current_password?.message}
          {...form.register("current_password")}
        />
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Checking…" : "Change email"}
        </Button>
      </DialogFooter>
    </form>
  );
}

const confirmSchema = z.object({
  code: z.string().refine(isSixDigits, "Enter the 6-digit code from the email."),
});
type ConfirmValues = z.infer<typeof confirmSchema>;

function ConfirmStep({
  email,
  onBack,
  onConfirmed,
}: {
  email: string;
  onBack: () => void;
  onConfirmed: (me: Me) => void;
}) {
  const id = useId();
  const codeId = `${id}-code`;
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ConfirmValues>({
    resolver: zodResolver(confirmSchema),
    mode: "onTouched",
    defaultValues: { code: "" },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (v: ConfirmValues) => accountApi.confirmEmailChange(v.code.replace(/\s/g, "")),
    meta: { handlesErrors: true },
    onSuccess: onConfirmed,
    onError: (error) => {
      if (isStatus(error, 400)) {
        form.setError("code", { type: "server", message: errorMessage(error) });
        form.setFocus("code");
      } else if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, ["code"]));
      } else {
        setFormError(errorMessage(error));
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Check your email</DialogTitle>
        <DialogDescription>
          We sent a 6-digit code to <span className="font-medium break-all text-foreground">{email}</span>. It works
          for 15 minutes.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.code}>
          <FieldLabel htmlFor={codeId}>Code from the email</FieldLabel>
          <OneTimeCodeField
            id={codeId}
            aria-invalid={!!errors.code}
            aria-describedby={errors.code ? `${codeId}-error` : undefined}
            {...form.register("code")}
          />
          <FieldError id={`${codeId}-error`}>{errors.code?.message}</FieldError>
        </Field>
      </FieldGroup>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onBack} {...keepFieldFocus}>
          Back
        </Button>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Confirming…" : "Confirm"}
        </Button>
      </DialogFooter>
    </form>
  );
}
