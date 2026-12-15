import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { NewPasswordFields } from "@/components/common/NewPasswordFields";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { newPasswordSchema } from "@/features/users/password";
import { keepFieldFocus, sixDigitCode, stripSpaces } from "@/lib/codes";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { signInApi } from "./api";
import { AuthHeading, AuthLayout } from "./AuthLayout";
import { useSignin } from "./signin-look";

// The same words whether or not the address has an account, so the page can't be used to find accounts.
const SENT = "If that address belongs to an active account, we've emailed a code. It works for 15 minutes.";

/** 503 (no email server) arrives in plain words from the server; a 429 doesn't. */
function requestErrorMessage(error: unknown): string {
  if (isStatus(error, 429)) return "Too many requests. Wait a minute and try again.";
  return errorMessage(error);
}

export function ForgotPasswordPage() {
  useDocumentTitle("Reset your password");
  const navigate = useNavigate();
  const { paths } = useSignin();
  // null until a code has been asked for; kept separately so "Use a different email" can prefill it.
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [lastEmail, setLastEmail] = useState("");

  const onSent = (email: string) => {
    setLastEmail(email);
    setSentTo(email);
  };

  const onChanged = () => {
    toast.success("Password changed. Sign in with your new password.");
    navigate(paths.signIn, { replace: true });
  };

  return (
    <AuthLayout>
      <AuthHeading
        title="Reset your password"
        description={
          sentTo === null
            ? "Enter your work email and we'll email you a code to choose a new password."
            : "Enter the code from the email and choose a new password."
        }
      />
      <Card>
        <CardContent>
          {sentTo === null ? (
            <EmailStep defaultEmail={lastEmail} onSent={onSent} />
          ) : (
            <ResetStep email={sentTo} onChangeEmail={() => setSentTo(null)} onChanged={onChanged} />
          )}
        </CardContent>
      </Card>
      <Link
        to={paths.signIn}
        className="mt-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
      >
        <ArrowLeftIcon className="size-4" aria-hidden="true" />
        Back to sign in
      </Link>
    </AuthLayout>
  );
}

const emailSchema = z.object({
  email: z.string().trim().min(1, "Enter your work email.").email("Enter a valid email address."),
});
type EmailValues = z.infer<typeof emailSchema>;

function EmailStep({ defaultEmail, onSent }: { defaultEmail: string; onSent: (email: string) => void }) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<EmailValues>({
    resolver: zodResolver(emailSchema),
    mode: "onTouched",
    defaultValues: { email: defaultEmail },
  });
  const { errors } = form.formState;

  const request = useMutation({
    mutationFn: (v: EmailValues) => signInApi.requestPasswordReset(v.email),
    meta: { handlesErrors: true },
    onSuccess: (_data, v) => onSent(v.email),
    onError: (error) => setFormError(requestErrorMessage(error)),
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    request.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <FormError message={formError} />
      <Field data-invalid={!!errors.email}>
        <FieldLabel htmlFor={`${id}-email`}>Work email</FieldLabel>
        <Input
          id={`${id}-email`}
          type="email"
          autoComplete="username"
          autoFocus
          aria-invalid={!!errors.email}
          aria-describedby={errors.email ? `${id}-email-error` : undefined}
          {...form.register("email")}
        />
        <FieldError id={`${id}-email-error`}>{errors.email?.message}</FieldError>
      </Field>
      <Button type="submit" size="lg" className="w-full" disabled={request.isPending}>
        {request.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {request.isPending ? "Sending…" : "Send code"}
      </Button>
    </form>
  );
}

const resetSchema = z.object({ code: sixDigitCode("Enter the code from the email.") }).and(newPasswordSchema);
type ResetValues = z.infer<typeof resetSchema>;
const SERVER_FIELDS = ["code", "new_password"] as const;

function ResetStep({
  email,
  onChangeEmail,
  onChanged,
}: {
  email: string;
  onChangeEmail: () => void;
  onChanged: () => void;
}) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<ResetValues>({
    resolver: zodResolver(resetSchema),
    mode: "onTouched",
    defaultValues: { code: "", new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  const reset = useMutation({
    mutationFn: (v: ResetValues) =>
      signInApi.confirmPasswordReset({ email, code: stripSpaces(v.code), new_password: v.new_password }),
    meta: { handlesErrors: true },
    onSuccess: onChanged,
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // 400: a wrong or expired code. 422: a new password the server won't take.
        setFormError(applyFieldErrors(form, error.fieldErrors, SERVER_FIELDS));
      } else {
        setFormError(requestErrorMessage(error));
      }
    },
  });

  // Asking again within a minute keeps the earlier code working; the answer is the same either way.
  const resend = useMutation({
    mutationFn: () => signInApi.requestPasswordReset(email),
    meta: { handlesErrors: true },
    onSuccess: () => toast.success(SENT),
    onError: (error) => setFormError(requestErrorMessage(error)),
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    reset.mutate(values);
  });

  const codeHint = `${id}-code-hint`;

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <p className="rounded-md bg-muted px-3 py-2 text-sm text-muted-foreground">{SENT}</p>
      <p className="text-sm">
        Resetting the password for <span className="font-medium break-all">{email}</span>.{" "}
        <Button type="button" variant="link" className="h-auto px-0" onClick={onChangeEmail} {...keepFieldFocus}>
          Use a different email
        </Button>
      </p>
      <FormError message={formError} />
      <FieldGroup>
        <Field data-invalid={!!errors.code}>
          <FieldLabel htmlFor={`${id}-code`}>Code from the email</FieldLabel>
          <OneTimeCodeField
            id={`${id}-code`}
            autoFocus
            aria-invalid={!!errors.code}
            aria-describedby={errors.code ? `${codeHint} ${id}-code-error` : codeHint}
            {...form.register("code")}
          />
          <FieldDescription id={codeHint}>
            Didn&apos;t get it? Check your spam folder, or{" "}
            <Button
              type="button"
              variant="link"
              className="h-auto px-0 align-baseline"
              disabled={resend.isPending}
              {...keepFieldFocus}
              onClick={() => {
                setFormError(null);
                resend.mutate();
              }}
            >
              {resend.isPending ? "Sending…" : "Send a new code"}
            </Button>
          </FieldDescription>
          <FieldError id={`${id}-code-error`}>{errors.code?.message}</FieldError>
        </Field>

        <NewPasswordFields
          value={newPassword}
          newPassword={{ ...form.register("new_password"), error: errors.new_password?.message }}
          confirmPassword={{ ...form.register("confirm_password"), error: errors.confirm_password?.message }}
        />
      </FieldGroup>
      <Button type="submit" size="lg" className="w-full" disabled={reset.isPending}>
        {reset.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {reset.isPending ? "Changing…" : "Change password"}
      </Button>
    </form>
  );
}
