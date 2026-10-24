import { zodResolver } from "@hookform/resolvers/zod";
import { EyeIcon, EyeOffIcon, PhoneCallIcon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { z } from "zod";
import { fetchMe, useAuth } from "@/auth/auth";
import { FormError } from "@/components/common/states";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { api } from "@/lib/api";
import { APP_NAME } from "@/lib/app";
import { ApiError, errorMessage } from "@/lib/errors";
import { safeNext } from "@/lib/safe-next";
import { ThemeMenu } from "@/components/layout/HeaderMenus";

const schema = z.object({
  email: z.string().trim().min(1, "Enter your work email.").email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type Values = z.infer<typeof schema>;

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "That email and password don't match an active account.";
    if (error.status === 429) return "Too many sign-in attempts. Wait a minute and try again.";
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
  const [formError, setFormError] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const expired = params.has("next");

  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });
  const { errors, isSubmitting } = form.formState;

  if (status === "authenticated") return <Navigate to={next} replace />;

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await api.post("/auth/login", values);
      const me = await fetchMe();
      if (!me) throw new Error("Signed in, but the session couldn't be loaded. Try again.");
      signedIn(me);
      navigate(next, { replace: true });
    } catch (err) {
      setFormError(loginErrorMessage(err));
      form.setFocus("password");
    }
  });

  return (
    <div className="grid min-h-svh lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      {/* The sign panel: the same charcoal and signage yellow as the app's sidebar. */}
      <aside className="hidden flex-col justify-between bg-sidebar p-10 text-sidebar-foreground lg:flex">
        <div className="flex items-center gap-3">
          <span className="flex size-10 items-center justify-center rounded-md bg-sidebar-primary text-sidebar-primary-foreground">
            <PhoneCallIcon className="size-5" aria-hidden="true" />
          </span>
          <span className="grid leading-tight">
            <span className="text-lg font-semibold">{APP_NAME}</span>
            <span className="text-sm text-sidebar-muted-foreground">AI Receptionist</span>
          </span>
        </div>
        <p className="max-w-sm text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance">
          Every client&apos;s phone line, on one board.
        </p>
        <p className="text-xs text-sidebar-muted-foreground">Access is restricted to authorised personnel. Activity is logged.</p>
      </aside>
      <div className="relative flex flex-col items-center justify-center bg-background px-4 py-12">
      <div className="absolute top-3 right-3">
        <ThemeMenu />
      </div>
      <main className="w-full max-w-sm">
        <div className="mb-8">
          <span className="mb-4 flex size-11 items-center justify-center rounded-md bg-primary text-primary-foreground lg:hidden">
            <PhoneCallIcon className="size-5" aria-hidden="true" />
          </span>
          <h1 className="font-heading text-[2rem] leading-tight font-semibold tracking-[-0.02em]">Sign in</h1>
          <p className="mt-1 text-sm text-muted-foreground">{APP_NAME} administration</p>
        </div>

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
                </Field>
              </FieldGroup>
              <Button type="submit" size="lg" className="w-full" disabled={isSubmitting}>
                {isSubmitting && <Spinner data-icon="inline-start" aria-hidden="true" />}
                {isSubmitting ? "Signing in…" : "Sign in"}
              </Button>
            </form>
          </CardContent>
        </Card>
        <p className="mt-6 text-xs text-muted-foreground lg:hidden">
          Access is restricted to authorised personnel. Activity is logged.
        </p>
      </main>
      </div>
    </div>
  );
}
