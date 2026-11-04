import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLinkIcon } from "lucide-react";
import { type RefObject, useEffect, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { fetchMe, useAuth } from "@/auth/auth";
import { NewPasswordFields } from "@/components/common/NewPasswordFields";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { PasswordInput } from "@/components/common/PasswordInput";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { type SignInOptions, signInApi, signInOptionsQuery } from "@/features/login/api";
import { AuthHeading, AuthLayout } from "@/features/login/AuthLayout";
import { geminiKeyQuery, systemApi, systemKeys } from "@/features/system/api";
import { tenantsQuery } from "@/features/tenants/api";
import { NewTenantDialog } from "@/features/tenants/NewTenantDialog";
import { applyFieldErrors } from "@/features/users/form-errors";
import { newPasswordSchema } from "@/features/users/password";
import { APP_NAME } from "@/lib/app";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";

const STEPS = 3;
const API_KEY = /^[A-Za-z0-9._-]{20,200}$/;

function Loading() {
  return (
    <div className="flex justify-center py-12" role="status" aria-label="Loading">
      <Spinner className="size-6 text-muted-foreground" />
    </div>
  );
}

/**
 * Moves focus to the new step's heading when one step gives way to the next, so screen readers hear where they are.
 * Not on the first step shown (after loading): its field has the focus.
 */
function useStepHeading(step: string) {
  const heading = useRef<HTMLHeadingElement>(null);
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (step === "loading") return;
    if (shown.current !== null && shown.current !== step) heading.current?.focus();
    shown.current = step;
  }, [step]);
  return heading;
}

/**
 * /welcome, the first visit: the installer asks nothing, so this is where Keevah is set up. Before anyone can
 * sign in it creates the first super admin (with the setup code the installer printed); signed in as that super
 * admin it asks for the Gemini key and the first organisation, each of which can be left for later. Everyone
 * else goes to sign in, or to their dashboard.
 */
export function WelcomePage() {
  useDocumentTitle("Welcome");
  const { status, user, error, retry } = useAuth();
  const options = useQuery({ ...signInOptionsQuery(), enabled: status === "anonymous" });

  if (status === "loading" || (status === "anonymous" && options.isPending)) {
    return (
      <AuthLayout>
        <Loading />
      </AuthLayout>
    );
  }
  if (status === "error" || options.isError) {
    return (
      <AuthLayout>
        <ErrorState
          error={status === "error" ? error : options.error}
          onRetry={status === "error" ? retry : () => void options.refetch()}
        />
      </AuthLayout>
    );
  }
  if (status === "authenticated") {
    if (user?.role !== "super_admin") return <Navigate to="/" replace />;
    return <FinishSetup />;
  }
  // Set up already: sign in, then come back for any step still to do (a super admin's Gemini key or first
  // organisation). The way to sign in when two-step sign-in must be set up first, too.
  if (!options.data?.first_run) return <Navigate to="/login?next=%2Fwelcome" replace />;
  return <CreateAccount codeRequired={!!options.data.setup_code_required} />;
}

// ------------------------------------------------------------------ step 1: the first super admin

const accountSchema = z
  .object({
    setup_code: z.string().trim(),
    full_name: z.string().trim().min(1, "Enter your name.").max(200, "Use 200 characters or fewer."),
    email: z.string().trim().min(1, "Enter your work email.").email("Enter a valid email address."),
  })
  .and(newPasswordSchema);
type AccountValues = z.infer<typeof accountSchema>;
const ACCOUNT_FIELDS = ["setup_code", "full_name", "email", "new_password"] as const;

/** The setup code from the link the installer printed ("#code=…"): after "#", so it never reaches a server log. */
function codeFrom(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get("code")?.trim() ?? "";
}

function CreateAccount({ codeRequired }: { codeRequired: boolean }) {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { signedIn } = useAuth();
  const [linkCode] = useState(() => codeFrom(location.hash));
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    // Out of the address bar and the history straight away; kept only in the form.
    if (location.hash) navigate({ pathname: location.pathname, search: location.search }, { replace: true });
  }, [location.hash, location.pathname, location.search, navigate]);

  const form = useForm<AccountValues>({
    resolver: zodResolver(
      codeRequired
        ? accountSchema.refine((v) => v.setup_code.length > 0, {
            path: ["setup_code"],
            message: "Enter the setup code from the end of the installation.",
          })
        : accountSchema,
    ),
    mode: "onTouched",
    defaultValues: { setup_code: linkCode, full_name: "", email: "", new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  const create = useMutation({
    mutationFn: async (values: AccountValues) => {
      const body = { setup_code: values.setup_code, full_name: values.full_name, email: values.email };
      await signInApi.createFirstAdmin({ ...body, password: values.new_password });
      return signInApi.login({ email: values.email, password: values.new_password });
    },
    meta: { handlesErrors: true },
    onSuccess: async (result) => {
      // There's an account now: the sign-in page must stop sending people here. Told only once this page can't act
      // on it while still signed out on step 1, which would send it to the sign-in page and on to the dashboard.
      const setUp = () =>
        queryClient.setQueryData<SignInOptions>(
          signInOptionsQuery().queryKey,
          (old) => old && { ...old, first_run: false, setup_code_required: false },
        );
      if (result.status !== "signed_in") {
        // Two-step sign-in is required for admins here: the sign-in page sets it up, then comes back.
        toast.success("Your account is ready. Sign in to finish setting up.");
        navigate("/login?next=%2Fwelcome", { replace: true });
        setUp();
        return;
      }
      const me = await fetchMe();
      if (me) signedIn(me);
      setUp();
    },
    onError: (error) => {
      if (isStatus(error, 409) && !(error instanceof ApiError && error.fieldErrors.email)) {
        toast("Keevah is already set up. Sign in instead.");
        void queryClient.invalidateQueries({ queryKey: signInOptionsQuery().queryKey });
        navigate("/login", { replace: true });
        return;
      }
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const { password, ...rest } = error.fieldErrors;
        setFormError(applyFieldErrors(form, password ? { ...rest, new_password: password } : rest, ACCOUNT_FIELDS));
        return;
      }
      setFormError(isStatus(error, 429) ? "Too many tries. Wait a minute and try again." : errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    create.mutate(values);
  });

  return (
    <AuthLayout>
      <AuthHeading
        eyebrow={`Step 1 of ${STEPS}`}
        title={`Welcome to ${APP_NAME}`}
        description="Create your account first. You'll be its super admin: you add each organisation and its people."
      />
      <Card>
        <CardContent>
          <form onSubmit={onSubmit} noValidate className="space-y-5">
            <FormError message={formError} />
            <FieldGroup>
              {codeRequired && (
                <Field data-invalid={!!errors.setup_code}>
                  <FieldLabel htmlFor="setup-code">Setup code</FieldLabel>
                  <Input
                    id="setup-code"
                    autoComplete="off"
                    autoCapitalize="characters"
                    spellCheck={false}
                    className="font-mono uppercase"
                    autoFocus={!linkCode}
                    aria-invalid={!!errors.setup_code}
                    aria-describedby={errors.setup_code ? "setup-code-hint setup-code-error" : "setup-code-hint"}
                    {...form.register("setup_code")}
                  />
                  <FieldDescription id="setup-code-hint">
                    {linkCode
                      ? "Filled in from the installer's link."
                      : "The installer showed it at the end, with this page's address."}
                  </FieldDescription>
                  <FieldError id="setup-code-error">{errors.setup_code?.message}</FieldError>
                </Field>
              )}
              <Field data-invalid={!!errors.full_name}>
                <FieldLabel htmlFor="full-name">Your name</FieldLabel>
                <Input
                  id="full-name"
                  autoComplete="name"
                  autoFocus={!codeRequired || !!linkCode}
                  aria-invalid={!!errors.full_name}
                  aria-describedby={errors.full_name ? "full-name-error" : undefined}
                  {...form.register("full_name")}
                />
                <FieldError id="full-name-error">{errors.full_name?.message}</FieldError>
              </Field>
              <Field data-invalid={!!errors.email}>
                <FieldLabel htmlFor="email">Work email</FieldLabel>
                <Input
                  id="email"
                  type="email"
                  autoComplete="username"
                  aria-invalid={!!errors.email}
                  aria-describedby={errors.email ? "email-error" : "email-hint"}
                  {...form.register("email")}
                />
                <FieldDescription id="email-hint">You sign in with it.</FieldDescription>
                <FieldError id="email-error">{errors.email?.message}</FieldError>
              </Field>
              <NewPasswordFields
                value={newPassword}
                newPassword={{ ...form.register("new_password"), error: errors.new_password?.message }}
                confirmPassword={{ ...form.register("confirm_password"), error: errors.confirm_password?.message }}
              />
            </FieldGroup>
            <Button type="submit" size="lg" className="w-full" disabled={create.isPending}>
              {create.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {create.isPending ? "Creating your account…" : "Create account"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </AuthLayout>
  );
}

// ------------------------------------------------------------------ steps 2 and 3, signed in

function FinishSetup() {
  const key = useQuery(geminiKeyQuery());
  const tenants = useQuery(tenantsQuery());
  const [keyLater, setKeyLater] = useState(false);
  const step = !key.data || !tenants.data ? "loading" : !key.data.configured && !keyLater ? "gemini" : "organisation";
  const heading = useStepHeading(step);

  if (key.isError || tenants.isError) {
    return (
      <AuthLayout>
        <ErrorState
          error={key.error ?? tenants.error}
          onRetry={() => {
            void key.refetch();
            void tenants.refetch();
          }}
        />
      </AuthLayout>
    );
  }
  if (step === "loading") {
    return (
      <AuthLayout>
        <Loading />
      </AuthLayout>
    );
  }
  if (step === "organisation" && tenants.data && tenants.data.length > 0) return <Navigate to="/" replace />;
  return (
    <AuthLayout>
      {step === "gemini" ? (
        <GeminiStep headingRef={heading} onLater={() => setKeyLater(true)} />
      ) : (
        <OrganisationStep headingRef={heading} />
      )}
    </AuthLayout>
  );
}

const keySchema = z.object({
  api_key: z
    .string()
    .trim()
    .min(1, "Paste the API key.")
    .regex(API_KEY, "That doesn't look like an API key: letters, digits, - and _, with no spaces."),
});
type KeyValues = z.infer<typeof keySchema>;

function GeminiStep({
  headingRef,
  onLater,
}: {
  headingRef: RefObject<HTMLHeadingElement | null>;
  onLater: () => void;
}) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<KeyValues>({ resolver: zodResolver(keySchema), defaultValues: { api_key: "" } });
  const { errors } = form.formState;

  const save = useMutation({
    mutationFn: (values: KeyValues) => systemApi.saveGeminiKey(values.api_key),
    meta: { handlesErrors: true },
    onSuccess: (state) => {
      toast.success("Gemini key saved.");
      queryClient.setQueryData(systemKeys.geminiKey, state);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.fieldErrors.api_key) {
        form.setError("api_key", { type: "server", message: error.fieldErrors.api_key });
        form.setFocus("api_key");
        return;
      }
      setFormError(isStatus(error, 429) ? "Too many tries. Wait a minute and try again." : errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    save.mutate(values);
  });

  return (
    <>
      <AuthHeading
        ref={headingRef}
        eyebrow={`Step 2 of ${STEPS}`}
        title="Connect Google Gemini"
        description="The receptionist's voice and the call summaries come from Google Gemini. Keevah needs an API key with access to the Live voice models."
      />
      <Card>
        <CardContent>
          <form onSubmit={onSubmit} noValidate className="space-y-5">
            <FormError message={formError} />
            <Field data-invalid={!!errors.api_key}>
              <FieldLabel htmlFor="gemini-key">Gemini API key</FieldLabel>
              <PasswordInput
                id="gemini-key"
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                autoFocus
                aria-invalid={!!errors.api_key}
                aria-describedby={errors.api_key ? "gemini-key-hint gemini-key-error" : "gemini-key-hint"}
                {...form.register("api_key")}
              />
              <FieldDescription id="gemini-key-hint">
                Make one at{" "}
                <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer noopener">
                  aistudio.google.com/apikey
                  <ExternalLinkIcon className="ml-0.5 inline size-3.5 align-[-2px]" aria-label="(opens in a new tab)" />
                </a>
                . It's checked with Google, then stored encrypted.
              </FieldDescription>
              <FieldError id="gemini-key-error">{errors.api_key?.message}</FieldError>
            </Field>
            <Button type="submit" size="lg" className="w-full" disabled={save.isPending}>
              {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {save.isPending ? "Checking with Google…" : "Save key"}
            </Button>
          </form>
        </CardContent>
      </Card>
      <Button variant="link" className="mt-4 px-0 text-muted-foreground" onClick={onLater}>
        I'll add it later
      </Button>
      <p className="text-sm text-muted-foreground">
        Until there's a key the dashboard works, but calls go straight to a person. It's in Settings → AI models.
      </p>
    </>
  );
}

function OrganisationStep({ headingRef }: { headingRef: RefObject<HTMLHeadingElement | null> }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <AuthHeading
        ref={headingRef}
        eyebrow={`Step 3 of ${STEPS}`}
        title="Add your first organisation"
        description="An organisation is one business whose calls Keevah answers: its phone system, its departments and its receptionist."
      />
      <Card>
        <CardContent className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Have ready the PBX's address and an AMI login on it. Its setup checklist then takes you through the rest:
            the AI's extension, departments, opening hours and a test call.
          </p>
          <Button size="lg" className="w-full" onClick={() => setOpen(true)}>
            Add the first organisation
          </Button>
        </CardContent>
      </Card>
      <Button variant="link" asChild className="mt-4 px-0 text-muted-foreground">
        <Link to="/">Skip for now and open the dashboard</Link>
      </Button>
      <NewTenantDialog open={open} onOpenChange={setOpen} />
    </>
  );
}
