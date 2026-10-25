import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon, RotateCwIcon } from "lucide-react";
import { lazy, Suspense, useEffect, useId, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { isSixDigits, keepFieldFocus } from "@/lib/codes";
import { RecoveryCodes } from "@/components/common/RecoveryCodes";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { APP_NAME } from "@/lib/app";
import { errorMessage, isStatus } from "@/lib/errors";
import { AuthHeading } from "./AuthLayout";
import { signInApi } from "./api";

// Its own chunk, so the QR library loads only for someone setting up two-step sign-in.
const QrCode = lazy(() => import("@/features/account/QrCode"));

const schema = z.object({
  code: z.string().superRefine((value, ctx) => {
    const code = value.trim();
    const problem = !code ? "Enter the 6-digit code from your app." : isSixDigits(code) ? null : "The code is 6 digits.";
    if (problem) ctx.addIssue({ code: "custom", message: problem });
  }),
});
type Values = z.infer<typeof schema>;

/** "JBSWY3DPEHPK3PXP" as "JBSW Y3DP EHPK 3PXP", easier to type into an app. */
const groupsOfFour = (secret: string) => secret.match(/.{1,4}/g)?.join(" ") ?? secret;

/**
 * Forced enrolment while signing in: the sign-in policy requires two-step sign-in for this person and they
 * haven't set it up. Confirming the first code finishes the sign-in on the server (the session cookies are
 * set), but the page waits for the recovery codes to be saved before calling `onDone`.
 */
export default function TwoStepSetup({
  email,
  onDone,
  onExpired,
  onBack,
  describeError,
}: {
  /** Labels the recovery codes file. */
  email: string;
  /** Load the user and go on. May throw; the message shows above the codes. */
  onDone: () => Promise<void>;
  /** The sign-in timed out (410): start again from the password. */
  onExpired: (message: string) => void;
  onBack: () => void;
  describeError: (error: unknown) => string;
}) {
  const id = useId();
  const [codes, setCodes] = useState<string[] | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [finishError, setFinishError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: { code: "" } });
  const { errors } = form.formState;

  const start = useMutation({
    mutationFn: signInApi.startRequiredSetup,
    meta: { handlesErrors: true },
    onError: (error) => {
      if (isStatus(error, 410)) onExpired(errorMessage(error));
    },
  });

  // Each start replaces the secret on the server, so ask exactly once (StrictMode runs effects twice).
  const started = useRef(false);
  const { mutate: begin } = start;
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    begin();
  }, [begin]);

  const confirm = useMutation({
    mutationFn: (v: Values) => signInApi.confirmRequiredSetup(v.code.replace(/\s/g, "")),
    meta: { handlesErrors: true },
    onSuccess: ({ recovery_codes }) => setCodes(recovery_codes),
    onError: (error) => {
      if (isStatus(error, 401)) {
        form.setError("code", { type: "server", message: "That code isn't right. Check the app and try again." });
        form.setFocus("code");
      } else if (isStatus(error, 410)) {
        onExpired(errorMessage(error));
      } else {
        setFormError(describeError(error));
        form.setFocus("code");
      }
    },
  });

  const showingCodes = codes !== null;
  // A new heading for each view (keyed below), focused so screen readers announce where they are.
  useEffect(() => {
    headingRef.current?.focus();
  }, [showingCodes]);

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    confirm.mutate(values);
  });

  const finish = async () => {
    setFinishError(null);
    try {
      await onDone();
    } catch (error) {
      setFinishError(errorMessage(error));
    }
  };

  if (codes) {
    return (
      <>
        <AuthHeading
          key="codes"
          ref={headingRef}
          title="Save your recovery codes"
          description="Two-step sign-in is on. Save these codes, then continue to sign in."
        />
        <Card>
          <CardContent className="space-y-4">
            <FormError message={finishError} />
            <RecoveryCodes codes={codes} account={email} doneLabel="Continue" onDone={() => void finish()} />
          </CardContent>
        </Card>
      </>
    );
  }

  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const setup = start.data;
  const loading = !setup;

  return (
    <>
      <AuthHeading
        key="setup"
        ref={headingRef}
        title="Set up two-step sign-in"
        description="The sign-in policy requires two-step sign-in for your role. Set it up now to finish signing in."
      />
      <Card>
        <CardContent>
          {start.isError ? (
            <div className="space-y-4">
              <FormError message={describeError(start.error)} />
              <Button type="button" variant="outline" onClick={() => start.mutate()}>
                <RotateCwIcon data-icon="inline-start" aria-hidden="true" />
                Try again
              </Button>
            </div>
          ) : (
            <form onSubmit={onSubmit} noValidate className="space-y-5">
              <FormError message={formError} />
              <div className="space-y-3">
                <p className="text-sm">
                  Scan this QR code with an authenticator app, such as Google Authenticator, Microsoft Authenticator or
                  1Password.
                </p>
                {setup ? (
                  <>
                    <Suspense fallback={<Skeleton className="size-46" />}>
                      <QrCode value={setup.otpauth_uri} />
                    </Suspense>
                    <div className="text-sm">
                      <p className="text-muted-foreground">Can&apos;t scan it? Enter this key instead</p>
                      <p className="mt-1 font-mono break-all select-all">{groupsOfFour(setup.secret)}</p>
                    </div>
                  </>
                ) : (
                  <div className="space-y-3" role="status" aria-label="Loading">
                    <Skeleton className="size-46" />
                    <Skeleton className="h-5 w-56" />
                  </div>
                )}
              </div>
              <Field data-invalid={!!errors.code}>
                <FieldLabel htmlFor={`${id}-code`}>6-digit code</FieldLabel>
                <OneTimeCodeField
                  id={`${id}-code`}
                  disabled={loading}
                  aria-invalid={!!errors.code}
                  aria-describedby={errors.code ? `${hintId} ${errorId}` : hintId}
                  {...form.register("code")}
                />
                <FieldDescription id={hintId}>Enter the code the app shows for {APP_NAME}.</FieldDescription>
                <FieldError id={errorId}>{errors.code?.message}</FieldError>
              </Field>
              <Button type="submit" size="lg" className="w-full" disabled={loading || confirm.isPending}>
                {confirm.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                {confirm.isPending ? "Turning on…" : "Turn on two-step sign-in"}
              </Button>
            </form>
          )}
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
