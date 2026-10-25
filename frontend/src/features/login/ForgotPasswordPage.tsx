import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon, EyeIcon, EyeOffIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { isSixDigits, keepFieldFocus } from "@/lib/codes";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { passwordError } from "@/features/users/password";
import { PasswordChecklist } from "@/components/common/PasswordChecklist";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { signInApi } from "./api";
import { AuthHeading, AuthLayout } from "./AuthLayout";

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
  // null until a code has been asked for; kept separately so "Use a different email" can prefill it.
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [lastEmail, setLastEmail] = useState("");

  const onSent = (email: string) => {
    setLastEmail(email);
    setSentTo(email);
  };

  const onChanged = () => {
    toast.success("Password changed. Sign in with your new password.");
    navigate("/login", { replace: true });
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
        to="/login"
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

const resetSchema = z
  .object({
    code: z.string().superRefine((value, ctx) => {
      const code = value.trim();
      const problem = !code ? "Enter the code from the email." : isSixDigits(code) ? null : "The code is 6 digits.";
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
    new_password: z.string().superRefine((value, ctx) => {
      const problem = value ? passwordError(value) : "Enter a new password.";
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
    confirm_password: z.string(),
  })
  .superRefine((v, ctx) => {
    if (!v.confirm_password) {
      ctx.addIssue({ code: "custom", path: ["confirm_password"], message: "Enter the new password again." });
    } else if (v.confirm_password !== v.new_password) {
      ctx.addIssue({ code: "custom", path: ["confirm_password"], message: "The passwords don't match." });
    }
  });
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
  const [show, setShow] = useState(false);
  const form = useForm<ResetValues>({
    resolver: zodResolver(resetSchema),
    mode: "onTouched",
    defaultValues: { code: "", new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  const reset = useMutation({
    mutationFn: (v: ResetValues) =>
      signInApi.confirmPasswordReset({ email, code: v.code.replace(/\s/g, ""), new_password: v.new_password }),
    meta: { handlesErrors: true },
    onSuccess: onChanged,
    onError: (error) => {
      if (isStatus(error, 400)) {
        form.setError("code", { type: "server", message: errorMessage(error) });
        form.setFocus("code");
      } else if (isStatus(error, 422)) {
        setFormError(applyFieldErrors(form, (error as ApiError).fieldErrors, SERVER_FIELDS));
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

  const toggle = (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      className="absolute top-1/2 right-1 -translate-y-1/2"
      aria-label={show ? "Hide passwords" : "Show passwords"}
      aria-pressed={show}
      onClick={() => setShow((s) => !s)}
    >
      {show ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
    </Button>
  );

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

        <Field data-invalid={!!errors.new_password}>
          <FieldLabel htmlFor={`${id}-new`}>New password</FieldLabel>
          <div className="relative">
            <Input
              id={`${id}-new`}
              type={show ? "text" : "password"}
              autoComplete="new-password"
              spellCheck={false}
              className="pr-10"
              aria-invalid={!!errors.new_password}
              aria-describedby={`${id}-rules${errors.new_password ? ` ${id}-new-error` : ""}`}
              {...form.register("new_password")}
            />
            {toggle}
          </div>
          <PasswordChecklist id={`${id}-rules`} value={newPassword} invalid={!!errors.new_password} />
          <FieldError id={`${id}-new-error`}>{errors.new_password?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.confirm_password}>
          <FieldLabel htmlFor={`${id}-confirm`}>Confirm new password</FieldLabel>
          <Input
            id={`${id}-confirm`}
            type={show ? "text" : "password"}
            autoComplete="new-password"
            spellCheck={false}
            aria-invalid={!!errors.confirm_password}
            aria-describedby={errors.confirm_password ? `${id}-confirm-error` : undefined}
            {...form.register("confirm_password")}
          />
          <FieldError id={`${id}-confirm-error`}>{errors.confirm_password?.message}</FieldError>
        </Field>
      </FieldGroup>
      <Button type="submit" size="lg" className="w-full" disabled={reset.isPending}>
        {reset.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {reset.isPending ? "Changing…" : "Change password"}
      </Button>
    </form>
  );
}
