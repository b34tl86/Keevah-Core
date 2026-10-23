import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EyeIcon, EyeOffIcon, MonitorSmartphoneIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { RoleBadge, ToneBadge } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { passwordError } from "@/features/users/password";
import { PasswordChecklist } from "@/features/users/UserDialog";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import { formatDateTime, pluralize } from "@/lib/format";
import { accountApi, accountKeys, sessionsQuery } from "./api";

export function AccountPage() {
  const me = useUser();
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title="My account" description="Your profile, your password and the devices you're signed in on." />

      <Section id="profile" title="Profile" description="Ask an administrator if your name, email or role is wrong.">
        <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-muted-foreground">Name</dt>
            <dd className="font-medium">{me.full_name}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Email</dt>
            <dd className="font-medium break-all">{me.email}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Role</dt>
            <dd className="pt-0.5">
              <RoleBadge role={me.role} />
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Organisation</dt>
            <dd className="font-medium">{me.tenant_name ?? "All organisations"}</dd>
          </div>
        </dl>
      </Section>

      <PasswordSection />
      <DevicesSection />
    </div>
  );
}

const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Enter your current password."),
    new_password: z.string().superRefine((value, ctx) => {
      const problem = value ? passwordError(value) : "Enter a new password.";
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
    confirm_password: z.string(),
  })
  .refine((v) => v.new_password !== v.current_password, {
    path: ["new_password"],
    message: "Choose a password you aren't using now.",
  })
  .refine((v) => v.confirm_password === v.new_password, {
    path: ["confirm_password"],
    message: "The passwords don't match.",
  });
type PasswordValues = z.infer<typeof passwordSchema>;
const SERVER_FIELDS = ["current_password", "new_password"] as const;

function PasswordSection() {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const [show, setShow] = useState(false);
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    mode: "onTouched",
    defaultValues: { current_password: "", new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  const mutation = useMutation({
    mutationFn: (v: PasswordValues) =>
      accountApi.changePassword({ current_password: v.current_password, new_password: v.new_password }),
    meta: { handlesErrors: true },
    onSuccess: () => {
      form.reset();
      setShow(false);
      toast.success("Password changed. Your other devices have been signed out.");
      void queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
    },
    onError: (error) => {
      if (isStatus(error, 400)) {
        form.setError("current_password", { type: "server", message: errorMessage(error) });
        form.setFocus("current_password");
      } else if (isStatus(error, 422)) {
        setFormError(applyFieldErrors(form, (error as ApiError).fieldErrors, SERVER_FIELDS));
      } else {
        setFormError(errorMessage(error));
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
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

  return (
    <Section
      id="password"
      title="Password"
      description="Changing it signs you out everywhere except this browser."
    >
      <form onSubmit={onSubmit} noValidate className="grid max-w-md gap-4">
        <FormError message={formError} />
        <FieldGroup>
          <Field data-invalid={!!errors.current_password}>
            <FieldLabel htmlFor={`${id}-current`}>Current password</FieldLabel>
            <div className="relative">
              <Input
                id={`${id}-current`}
                type={show ? "text" : "password"}
                autoComplete="current-password"
                spellCheck={false}
                className="pr-10"
                aria-invalid={!!errors.current_password}
                aria-describedby={errors.current_password ? `${id}-current-error` : undefined}
                {...form.register("current_password")}
              />
              {toggle}
            </div>
            <FieldError id={`${id}-current-error`}>{errors.current_password?.message}</FieldError>
          </Field>

          <Field data-invalid={!!errors.new_password}>
            <FieldLabel htmlFor={`${id}-new`}>New password</FieldLabel>
            <Input
              id={`${id}-new`}
              type={show ? "text" : "password"}
              autoComplete="new-password"
              spellCheck={false}
              aria-invalid={!!errors.new_password}
              aria-describedby={`${id}-rules${errors.new_password ? ` ${id}-new-error` : ""}`}
              {...form.register("new_password")}
            />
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
        <div>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {mutation.isPending ? "Changing…" : "Change password"}
          </Button>
        </div>
      </form>
    </Section>
  );
}

function DevicesSection() {
  const sessions = useQuery(sessionsQuery());
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const others = (sessions.data ?? []).filter((s) => !s.current).length;

  const signOut = useMutation({
    mutationFn: accountApi.signOutOtherDevices,
    onSuccess: ({ ended }) => {
      toast.success(ended ? `Signed out ${pluralize(ended, "other device")}.` : "No other devices were signed in.");
      void queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
    },
  });

  const onSignOut = async () => {
    const ok = await confirm({
      title: "Sign out your other devices?",
      description: "Anyone using your account on another browser or phone will have to sign in again.",
      confirmLabel: "Sign out other devices",
      destructive: true,
    });
    if (ok) signOut.mutate();
  };

  return (
    <Section
      id="devices"
      title="Signed-in devices"
      description="Each browser you sign in on stays signed in for up to 7 days."
      action={
        <Button variant="outline" size="sm" disabled={others === 0 || signOut.isPending} onClick={() => void onSignOut()}>
          {signOut.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Sign out other devices
        </Button>
      }
    >
      {sessions.isError ? (
        <ErrorState error={sessions.error} title="Couldn't load your devices" onRetry={() => void sessions.refetch()} />
      ) : sessions.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : (
        <ul aria-label="Signed-in devices" className="divide-y">
          {sessions.data.map((s) => (
            <li key={s.id} className="flex items-center gap-3 py-3 first:pt-0 last:pb-0">
              <MonitorSmartphoneIcon aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1 text-sm">
                <div className="font-medium">
                  {s.current ? "This browser" : "Another device"}
                  {s.current && (
                    <ToneBadge tone="success" className="ml-2 align-middle">
                      Current
                    </ToneBadge>
                  )}
                </div>
                <div className="text-muted-foreground tabular-nums">
                  Signed in {formatDateTime(s.created_at)} · last active {formatDateTime(s.last_used_at)}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {sessions.isSuccess && (
        <p className="mt-4 border-t pt-4 text-sm text-muted-foreground">
          Device names aren't recorded. If you don't recognise a sign-in, sign out other devices and change your
          password.
        </p>
      )}
    </Section>
  );
}
