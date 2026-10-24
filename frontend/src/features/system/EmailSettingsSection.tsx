import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { EyeIcon, EyeOffIcon, MailCheckIcon } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { TestResult } from "@/components/common/TestResult";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage } from "@/lib/errors";
import {
  emailSettingsQuery,
  systemApi,
  systemKeys,
  type SystemEmailSettings,
  type SystemEmailSettingsUpdate,
} from "./api";

const HOSTNAME_RE = /^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$/;

const emailSettingsSchema = z.object({
  smtp_host: z
    .string()
    .trim()
    .refine((v) => v === "" || HOSTNAME_RE.test(v), "Enter a valid hostname (e.g. smtp.gmail.com)."),
  smtp_port: z
    .string()
    .trim()
    .refine((v) => v === "" || (/^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 65535), "Port must be 1 to 65535."),
  smtp_username: z.string().trim().max(255),
  smtp_password: z.string().max(255).optional(),
  smtp_from_email: z
    .string()
    .trim()
    .refine((v) => v === "" || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v), "Enter a valid sender email address."),
  smtp_use_tls: z.boolean(),
});

type EmailSettingsFormValues = z.infer<typeof emailSettingsSchema>;

const toFormValues = (s: SystemEmailSettings): EmailSettingsFormValues => ({
  smtp_host: s.smtp_host ?? "",
  smtp_port: s.smtp_port ? String(s.smtp_port) : "587",
  smtp_username: s.smtp_username ?? "",
  smtp_password: "",
  smtp_from_email: s.smtp_from_email ?? "",
  smtp_use_tls: s.smtp_use_tls ?? true,
});

export function EmailSettingsSection() {
  const query = useQuery(emailSettingsQuery());

  return (
    <Section
      id="email-settings"
      title="Email server"
      description="The mail server Keevah sends every organisation's call summaries through. Each organisation chooses who receives them in its Reception settings."
    >
      {query.isError ? (
        <ErrorState
          error={query.error}
          title="Couldn't load email settings"
          onRetry={() => void query.refetch()}
        />
      ) : query.isPending ? (
        <Skeleton className="h-64" aria-hidden="true" />
      ) : (
        <EmailSettingsForm saved={query.data} />
      )}
    </Section>
  );
}

function EmailSettingsForm({ saved }: { saved: SystemEmailSettings }) {
  const id = useId();
  const me = useUser();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);

  const form = useForm<EmailSettingsFormValues>({
    resolver: zodResolver(emailSettingsSchema),
    mode: "onTouched",
    defaultValues: toFormValues(saved),
  });
  const { errors, isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);

  useEffect(() => form.reset(toFormValues(saved)), [form, saved]);

  const useTls = useWatch({ control: form.control, name: "smtp_use_tls" }) ?? true;

  const save = useMutation({
    mutationFn: (values: SystemEmailSettingsUpdate) => systemApi.saveEmailSettings(values),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(systemKeys.emailSettings, updated);
      form.reset(toFormValues(updated));
      testSmtp.reset();
      toast.success("Email server saved.");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const testSmtp = useMutation({
    mutationFn: () => systemApi.testSmtp(),
    meta: { handlesErrors: true },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    const payload: SystemEmailSettingsUpdate = {
      smtp_host: values.smtp_host ? values.smtp_host.trim() : null,
      smtp_port: values.smtp_port ? Number(values.smtp_port) : 587,
      smtp_username: values.smtp_username ? values.smtp_username.trim() : null,
      smtp_from_email: values.smtp_from_email ? values.smtp_from_email.trim() : null,
      smtp_use_tls: values.smtp_use_tls,
    };
    if (values.smtp_password && values.smtp_password.length > 0) {
      payload.smtp_password = values.smtp_password;
    }
    save.mutate(payload);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      <FormError message={formError} />

      <FieldGroup>
        <div className="rounded-xl border bg-muted/20 p-4 sm:p-5">
          <div className="grid gap-4 sm:grid-cols-3">
            <Field data-invalid={!!errors.smtp_host} className="sm:col-span-2">
              <FieldLabel htmlFor={`${id}-host`}>SMTP host / server</FieldLabel>
              <Input
                id={`${id}-host`}
                autoComplete="off"
                spellCheck={false}
                placeholder="smtp.gmail.com or mail.example.com"
                className="font-mono text-sm"
                aria-invalid={!!errors.smtp_host}
                aria-describedby={errors.smtp_host ? `${id}-host-err` : undefined}
                {...form.register("smtp_host")}
              />
              <FieldError id={`${id}-host-err`}>{errors.smtp_host?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_port}>
              <FieldLabel htmlFor={`${id}-port`}>Port</FieldLabel>
              <Input
                id={`${id}-port`}
                type="number"
                inputMode="numeric"
                min={1}
                max={65535}
                placeholder="587"
                className="font-mono text-sm"
                aria-invalid={!!errors.smtp_port}
                aria-describedby={errors.smtp_port ? `${id}-port-err` : undefined}
                {...form.register("smtp_port")}
              />
              <FieldError id={`${id}-port-err`}>{errors.smtp_port?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_username} className="sm:col-span-2">
              <FieldLabel htmlFor={`${id}-user`}>SMTP username</FieldLabel>
              <Input
                id={`${id}-user`}
                autoComplete="off"
                spellCheck={false}
                placeholder="notifications@company.com"
                className="text-sm"
                aria-invalid={!!errors.smtp_username}
                aria-describedby={errors.smtp_username ? `${id}-user-err` : undefined}
                {...form.register("smtp_username")}
              />
              <FieldError id={`${id}-user-err`}>{errors.smtp_username?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_password} className="sm:col-span-2">
              <FieldLabel htmlFor={`${id}-pwd`}>SMTP password</FieldLabel>
              <div className="relative">
                <Input
                  id={`${id}-pwd`}
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  placeholder={saved.has_smtp_password ? "Leave blank to keep saved password" : "Enter SMTP password"}
                  className="pr-10 text-sm"
                  aria-invalid={!!errors.smtp_password}
                  aria-describedby={`${id}-pwd-desc${errors.smtp_password ? ` ${id}-pwd-err` : ""}`}
                  {...form.register("smtp_password")}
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
              <FieldDescription id={`${id}-pwd-desc`}>Stored securely encrypted.</FieldDescription>
              <FieldError id={`${id}-pwd-err`}>{errors.smtp_password?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_from_email} className="sm:col-span-2">
              <FieldLabel htmlFor={`${id}-from`}>From email address</FieldLabel>
              <Input
                id={`${id}-from`}
                type="email"
                autoComplete="email"
                placeholder="reception@company.com"
                className="text-sm font-mono"
                aria-invalid={!!errors.smtp_from_email}
                aria-describedby={errors.smtp_from_email ? `${id}-from-err` : undefined}
                {...form.register("smtp_from_email")}
              />
              <FieldError id={`${id}-from-err`}>{errors.smtp_from_email?.message}</FieldError>
            </Field>

            <Field className="sm:col-span-3">
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <Checkbox
                  checked={useTls}
                  onCheckedChange={(checked) => form.setValue("smtp_use_tls", !!checked, { shouldDirty: true })}
                />
                <span className="text-sm font-medium text-foreground">Use TLS / STARTTLS encryption</span>
              </label>
              <FieldDescription className="mt-1 pl-6">
                Recommended for port 587 (STARTTLS) or port 465 (SSL/TLS).
              </FieldDescription>
            </Field>
          </div>

          <div className="mt-5 grid gap-3 border-t pt-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isDirty || testSmtp.isPending || save.isPending}
                aria-describedby={`${id}-test-caption`}
                onClick={() => testSmtp.mutate()}
              >
                {testSmtp.isPending ? (
                  <Spinner data-icon="inline-start" aria-hidden="true" />
                ) : (
                  <MailCheckIcon data-icon="inline-start" aria-hidden="true" />
                )}
                {testSmtp.isPending ? "Sending…" : "Send a test email"}
              </Button>
              <p id={`${id}-test-caption`} className="text-xs text-muted-foreground">
                {isDirty ? "Save your changes first; the test uses the saved server." : `Goes to you, ${me.email}.`}
              </p>
            </div>
            <TestResult test={testSmtp} pending="Sending a test email…" failure="The test email wasn't sent" />
          </div>
        </div>
      </FieldGroup>

      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save email settings"}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={!isDirty || save.isPending}
          onClick={() => {
            form.reset(toFormValues(saved));
            testSmtp.reset();
            setFormError(null);
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}
