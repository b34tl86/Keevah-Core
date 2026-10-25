import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { EyeIcon, EyeOffIcon } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { z } from "zod";
import { fetchMe, useAuth } from "@/auth/auth";
import { FormError } from "@/components/common/states";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import type { SecondStepMethod } from "@/features/account/api";
import { APP_NAME } from "@/lib/app";
import { ApiError, errorMessage } from "@/lib/errors";
import { safeNext } from "@/lib/safe-next";
import { signInApi, signInOptionsQuery } from "./api";
import { AuthHeading, AuthLayout } from "./AuthLayout";
import { TwoStepForm } from "./TwoStepForm";

// Only the few people made to set up two-step sign-in need this (and its QR library).
const TwoStepSetup = lazy(() => import("./TwoStepSetup"));

const schema = z.object({
  email: z.string().trim().min(1, "Enter your work email.").email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type Values = z.infer<typeof schema>;

/** password, then (when two-step sign-in is on) a code, or (when it's required and not set up) setting it up. */
type Step = "password" | "code" | "setup";

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "That email and password don't match an active account.";
    if (error.status === 429) {
      // The account lockout says how long it lasts; the per-address rate limit doesn't.
      return error.message.startsWith("Too many failed sign-in attempts")
        ? error.message
        : "Too many sign-in attempts. Wait a minute and try again.";
    }
    if (error.status === 403) return "Your sign-in form expired. Reload the page and try again.";
  }
  return errorMessage(error);
}

export function LoginPage() {
  useDocumentTitle("Sign in");
  const { status, signedIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [step, setStep] = useState<Step>("password");
  const [methods, setMethods] = useState<SecondStepMethod[]>([]);
  const [account, setAccount] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const focusPasswordOnReturn = useRef(false);
  const expired = params.has("next");
  const options = useQuery(signInOptionsQuery());

  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });
  const { errors, isSubmitting } = form.formState;

  // Back from a later step the password form remounts (its email field autofocuses); put focus on the password.
  useEffect(() => {
    if (step !== "password" || !focusPasswordOnReturn.current) return;
    focusPasswordOnReturn.current = false;
    form.setFocus("password");
  }, [step, form]);

  // signedIn() is only ever called from finish(), so a later step is never cut short by this.
  if (status === "authenticated") return <Navigate to={next} replace />;

  /** The session cookies are set: load the user, then go where they were heading. */
  const finish = async () => {
    const me = await fetchMe();
    if (!me) throw new Error("Signed in, but the session couldn't be loaded. Try again.");
    signedIn(me);
    navigate(next, { replace: true });
  };

  /** Back to the password, which the server needs again before another second step. */
  const restart = (message: string | null) => {
    form.setValue("password", "");
    setShowPassword(false);
    setFormError(message);
    focusPasswordOnReturn.current = true;
    setStep("password");
  };

  /** The password has done its job: don't keep it in the hidden form while a later step shows. */
  const leavePasswordStep = (email: string, to: Step) => {
    form.setValue("password", "");
    setShowPassword(false);
    setAccount(email);
    setStep(to);
  };

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      const result = await signInApi.login(values);
      if (result.status === "two_step_required") {
        setMethods(result.methods ?? []);
        leavePasswordStep(values.email, "code");
      } else if (result.status === "two_step_setup_required") {
        leavePasswordStep(values.email, "setup");
      } else {
        await finish();
      }
    } catch (err) {
      setFormError(loginErrorMessage(err));
      form.setFocus("password");
    }
  });

  if (step === "code") {
    return (
      <AuthLayout>
        <TwoStepForm
          methods={methods}
          onVerified={finish}
          onExpired={restart}
          onBack={() => restart(null)}
          describeError={loginErrorMessage}
        />
      </AuthLayout>
    );
  }

  if (step === "setup") {
    return (
      <AuthLayout>
        <Suspense
          fallback={
            <div className="flex justify-center py-12" role="status" aria-label="Loading">
              <Spinner className="size-6 text-muted-foreground" />
            </div>
          }
        >
          <TwoStepSetup
            email={account}
            onDone={finish}
            onExpired={restart}
            onBack={() => restart(null)}
            describeError={loginErrorMessage}
          />
        </Suspense>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout>
      <AuthHeading title="Sign in" description={`${APP_NAME} administration`} />
      <Card>
        <CardContent>
          <form onSubmit={onSubmit} noValidate className="space-y-5">
            {expired && !formError && (
              <p className="rounded-md bg-muted px-3 py-2 text-sm text-muted-foreground">
                Sign in to continue where you left off.
              </p>
            )}
            <FormError message={formError} />
            <FieldGroup>
              <Field data-invalid={!!errors.email}>
                <FieldLabel htmlFor="email">Work email</FieldLabel>
                <Input
                  id="email"
                  type="email"
                  autoComplete="username"
                  autoFocus
                  aria-invalid={!!errors.email}
                  aria-describedby={errors.email ? "email-error" : undefined}
                  {...form.register("email")}
                />
                <FieldError id="email-error">{errors.email?.message}</FieldError>
              </Field>
              <Field data-invalid={!!errors.password}>
                <FieldLabel htmlFor="password">Password</FieldLabel>
                <div className="relative">
                  <Input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    className="pr-10"
                    aria-invalid={!!errors.password}
                    aria-describedby={errors.password ? "password-error" : undefined}
                    {...form.register("password")}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    className="absolute top-1/2 right-1 -translate-y-1/2"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((s) => !s)}
                  >
                    {showPassword ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
                  </Button>
                </div>
                <FieldError id="password-error">{errors.password?.message}</FieldError>
                {options.data?.password_reset && (
                  <Link
                    to="/forgot-password"
                    className="w-fit text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                  >
                    Forgot password?
                  </Link>
                )}
              </Field>
            </FieldGroup>
            <Button type="submit" size="lg" className="w-full" disabled={isSubmitting}>
              {isSubmitting && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {isSubmitting ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </AuthLayout>
  );
}
