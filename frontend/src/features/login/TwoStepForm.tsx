import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { isSixDigits, keepFieldFocus } from "@/lib/codes";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import type { SecondStepMethod } from "@/features/account/api";
import { APP_NAME } from "@/lib/app";
import { errorMessage, isStatus } from "@/lib/errors";
import { AuthHeading } from "./AuthLayout";
import { signInApi } from "./api";

const schema = z
  .object({ method: z.enum(["totp", "recovery_code"]), code: z.string() })
  .superRefine(({ method, code }, ctx) => {
    const value = code.trim();
    const problem =
      method === "recovery_code"
        ? value
          ? null
          : "Enter one of your recovery codes."
        : !value
          ? "Enter the 6-digit code from your app."
          : isSixDigits(value)
            ? null
            : "The code is 6 digits.";
    if (problem) ctx.addIssue({ code: "custom", path: ["code"], message: problem });
  });
type Values = z.infer<typeof schema>;

const WRONG_CODE = "That code isn't right.";

/** Warn when the last few recovery codes are going: running out means asking an administrator for a reset. */
function recoveryCodeUsed(left: number) {
  const message = `You used a recovery code. ${left === 0 ? "None" : left} left. Make new ones in My account.`;
  if (left <= 2) toast.warning(message, { duration: 10_000 });
  else toast.info(message);
}

/**
 * The second step of signing in: a code from the authenticator app, or one of the recovery codes.
 * The password step has already passed; the server holds the half-finished sign-in for a few minutes.
 */
export function TwoStepForm({
  methods,
  onVerified,
  onExpired,
  onBack,
  describeError,
}: {
  methods: readonly SecondStepMethod[];
  /** Load the user and go on. May throw; the message shows on this form. */
  onVerified: () => Promise<void>;
  /** The sign-in timed out or ran out of tries (410): start again from the password. */
  onExpired: (message: string) => void;
  onBack: () => void;
  /** The sign-in page's wording for lockouts and an expired form. */
  describeError: (error: unknown) => string;
}) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { method: "totp", code: "" },
  });
  const { errors } = form.formState;
  const method = useWatch({ control: form.control, name: "method" });
  const recovery = method === "recovery_code";
  const canUseRecovery = methods.includes("recovery_code");

  const verify = useMutation({
    mutationFn: (v: Values) => signInApi.verify({ code: v.code.replace(/\s/g, ""), method: v.method }),
    meta: { handlesErrors: true },
    onSuccess: async ({ recovery_codes_remaining: left }) => {
      if (typeof left === "number") recoveryCodeUsed(left);
      await onVerified();
    },
    onError: (error) => {
      if (isStatus(error, 401)) {
        form.setError("code", { type: "server", message: WRONG_CODE });
        form.setFocus("code");
      } else if (isStatus(error, 410)) {
        onExpired(errorMessage(error));
      } else {
        setFormError(describeError(error));
        form.setFocus("code");
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    verify.mutate(values);
  });

  // The field remounts (keyed by method) so it autofocuses and drops the other method's value and error.
  const switchMethod = () => {
    setFormError(null);
    form.reset({ method: recovery ? "totp" : "recovery_code", code: "" });
  };

  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;

  return (
    <>
      <AuthHeading
        title="Enter your code"
        descriptionId={hintId}
        description={
          recovery
            ? "Enter one of the recovery codes you saved when you set up two-step sign-in. Each code works once."
            : `Open your authenticator app and enter the 6-digit code for ${APP_NAME}.`
        }
      />
      <Card>
        <CardContent>
          <form onSubmit={onSubmit} noValidate className="space-y-5">
            <FormError message={formError} />
            <Field data-invalid={!!errors.code}>
              <FieldLabel htmlFor={`${id}-code`}>{recovery ? "Recovery code" : "6-digit code"}</FieldLabel>
              <OneTimeCodeField
                key={method}
                id={`${id}-code`}
                recovery={recovery}
                autoFocus
                aria-invalid={!!errors.code}
                aria-describedby={errors.code ? `${hintId} ${errorId}` : hintId}
                {...form.register("code")}
              />
              <FieldError id={errorId}>{errors.code?.message}</FieldError>
              {canUseRecovery && (
                <div>
                  <Button type="button" variant="link" className="h-auto px-0" onClick={switchMethod} {...keepFieldFocus}>
                    {recovery ? "Use a code from your app instead" : "Use a recovery code instead"}
                  </Button>
                </div>
              )}
            </Field>
            <Button type="submit" size="lg" className="w-full" disabled={verify.isPending}>
              {verify.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {verify.isPending ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </CardContent>
      </Card>
      <Button
        type="button"
        variant="link"
        className="mt-4 h-auto px-0 text-muted-foreground"
        onClick={onBack}
        {...keepFieldFocus}
      >
        <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
        Back
      </Button>
    </>
  );
}
