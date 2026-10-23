import type { UseMutationResult } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import { CircleCheckIcon, CircleXIcon, ClockIcon, EyeIcon, EyeOffIcon, MailCheckIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useFormState, useWatch, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import type { SmtpTestResult, Tenant } from "@/types/api";
import { describedBy, SMTP_FIELDS, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

export type SmtpTestMutation = UseMutationResult<SmtpTestResult, Error, void>;

export function NotificationsSection({
  form,
  tenant,
  smtpTest,
  saving,
}: {
  form: UseFormReturn<SettingsValues>;
  tenant: Tenant;
  smtpTest: SmtpTestMutation;
  saving: boolean;
}) {
  const { register } = form;
  const { errors } = form.formState;
  const { dirtyFields } = useFormState({ control: form.control, name: [...SMTP_FIELDS, "notification_email"] });
  const smtpDirty = SMTP_FIELDS.some((name) => dirtyFields[name]);
  const [showPassword, setShowPassword] = useState(false);

  const selectedTrigger = useWatch({ control: form.control, name: "email_trigger" }) ?? "all";
  const useTls = useWatch({ control: form.control, name: "smtp_use_tls" }) ?? true;

  return (
    <SettingsSection
      id="notifications"
      title="Email notifications"
      description="Send summaries, action items and call transcripts to your team whenever calls end."
    >
      <FieldGroup>
        <Field data-invalid={!!errors.notification_email}>
          <FieldLabel htmlFor="notification-email">Call notification email</FieldLabel>
          <FieldDescription id="notification-email-description">
            Where email summaries and transcripts are sent. Leave blank to disable email notifications.
          </FieldDescription>
          <Input
            id="notification-email"
            type="email"
            autoComplete="email"
            placeholder="reception@company.com"
            className="max-w-md font-mono"
            aria-invalid={!!errors.notification_email}
            aria-describedby={describedBy(
              "notification-email-description",
              errors.notification_email && "notification-email-error",
            )}
            {...register("notification_email")}
          />
          <FieldError id="notification-email-error">{errors.notification_email?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.email_trigger}>
          <FieldLabel id="email-trigger-label">When to send email</FieldLabel>
          <FieldDescription id="email-trigger-description">
            Choose whether to receive summaries for all calls or only when action is required.
          </FieldDescription>
          <div
            role="radiogroup"
            aria-labelledby="email-trigger-label"
            aria-describedby="email-trigger-description"
            className="grid max-w-xl grid-cols-1 gap-3 sm:grid-cols-2"
          >
            <div
              role="radio"
              aria-checked={selectedTrigger === "all"}
              tabIndex={0}
              onClick={() => form.setValue("email_trigger", "all", { shouldDirty: true, shouldValidate: true })}
              onKeyDown={(e) => {
                if (e.key === " " || e.key === "Enter") {
                  e.preventDefault();
                  form.setValue("email_trigger", "all", { shouldDirty: true, shouldValidate: true });
                }
              }}
              className={cn(
                "flex flex-col justify-between rounded-xl border p-3.5 text-left transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 select-none",
                selectedTrigger === "all"
                  ? "border-primary bg-primary/[0.04] shadow-xs ring-1 ring-primary/40"
                  : "border-border bg-card hover:border-muted-foreground/30 hover:bg-muted/40",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-foreground">All completed calls</span>
                <div
                  className={cn(
                    "flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors",
                    selectedTrigger === "all"
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-muted-foreground/40",
                  )}
                  aria-hidden="true"
                >
                  {selectedTrigger === "all" && <div className="size-1.5 rounded-full bg-background" />}
                </div>
              </div>
              <p className="mt-1 text-xs text-muted-foreground leading-relaxed">
                Receive an email summary for every completed or answered call.
              </p>
            </div>

            <div
              role="radio"
              aria-checked={selectedTrigger === "action_required"}
              tabIndex={0}
              onClick={() =>
                form.setValue("email_trigger", "action_required", { shouldDirty: true, shouldValidate: true })
              }
              onKeyDown={(e) => {
                if (e.key === " " || e.key === "Enter") {
                  e.preventDefault();
                  form.setValue("email_trigger", "action_required", { shouldDirty: true, shouldValidate: true });
                }
              }}
              className={cn(
                "flex flex-col justify-between rounded-xl border p-3.5 text-left transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 select-none",
                selectedTrigger === "action_required"
                  ? "border-primary bg-primary/[0.04] shadow-xs ring-1 ring-primary/40"
                  : "border-border bg-card hover:border-muted-foreground/30 hover:bg-muted/40",
              )}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-foreground">Only follow-ups &amp; voicemails</span>
                <div
                  className={cn(
                    "flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors",
                    selectedTrigger === "action_required"
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-muted-foreground/40",
                  )}
                  aria-hidden="true"
                >
                  {selectedTrigger === "action_required" && <div className="size-1.5 rounded-full bg-background" />}
                </div>
              </div>
              <p className="mt-1 text-xs text-muted-foreground leading-relaxed">
                Only notify when a voicemail was recorded, action items exist, or caller hung up.
              </p>
            </div>
          </div>
          <FieldError id="email-trigger-error">{errors.email_trigger?.message}</FieldError>
        </Field>

        <div className="rounded-xl border bg-muted/20 p-4 sm:p-5">
          <div className="mb-4">
            <h3 className="font-heading text-sm font-medium text-foreground">SMTP server configuration</h3>
            <p className="mt-1 text-xs text-muted-foreground leading-relaxed">
              Optional. Leave blank to use the platform's global mail service, or enter your organisation's SMTP
              credentials to send from your own domain.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            <Field data-invalid={!!errors.smtp_host} className="sm:col-span-2">
              <FieldLabel htmlFor="smtp-host">SMTP host / server</FieldLabel>
              <Input
                id="smtp-host"
                autoComplete="off"
                spellCheck={false}
                placeholder="smtp.gmail.com or mail.example.com"
                className="font-mono text-sm"
                aria-invalid={!!errors.smtp_host}
                aria-describedby={describedBy(errors.smtp_host && "smtp-host-error")}
                {...register("smtp_host")}
              />
              <FieldError id="smtp-host-error">{errors.smtp_host?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_port}>
              <FieldLabel htmlFor="smtp-port">Port</FieldLabel>
              <Input
                id="smtp-port"
                type="number"
                inputMode="numeric"
                min={1}
                max={65535}
                placeholder="587"
                className="font-mono text-sm"
                aria-invalid={!!errors.smtp_port}
                aria-describedby={describedBy(errors.smtp_port && "smtp-port-error")}
                {...register("smtp_port")}
              />
              <FieldError id="smtp-port-error">{errors.smtp_port?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_username} className="sm:col-span-2">
              <FieldLabel htmlFor="smtp-username">SMTP username</FieldLabel>
              <Input
                id="smtp-username"
                autoComplete="off"
                spellCheck={false}
                placeholder="notifications@company.com"
                className="text-sm"
                aria-invalid={!!errors.smtp_username}
                aria-describedby={describedBy(errors.smtp_username && "smtp-username-error")}
                {...register("smtp_username")}
              />
              <FieldError id="smtp-username-error">{errors.smtp_username?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_password} className="sm:col-span-2">
              <FieldLabel htmlFor="smtp-password">SMTP password</FieldLabel>
              <div className="relative">
                <Input
                  id="smtp-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  placeholder={
                    tenant.has_smtp_password ? "Leave blank to keep current password" : "Enter SMTP password"
                  }
                  className="pr-10 text-sm"
                  aria-invalid={!!errors.smtp_password}
                  aria-describedby={describedBy(
                    "smtp-password-description",
                    errors.smtp_password && "smtp-password-error",
                  )}
                  {...register("smtp_password")}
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
              <FieldDescription id="smtp-password-description">Stored securely encrypted.</FieldDescription>
              <FieldError id="smtp-password-error">{errors.smtp_password?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.smtp_from_email} className="sm:col-span-2">
              <FieldLabel htmlFor="smtp-from-email">From email address</FieldLabel>
              <Input
                id="smtp-from-email"
                type="email"
                autoComplete="off"
                placeholder="reception@company.com"
                className="font-mono text-sm"
                aria-invalid={!!errors.smtp_from_email}
                aria-describedby={describedBy(errors.smtp_from_email && "smtp-from-email-error")}
                {...register("smtp_from_email")}
              />
              <FieldError id="smtp-from-email-error">{errors.smtp_from_email?.message}</FieldError>
            </Field>

            <div className="flex items-center gap-2 pt-2 sm:col-span-3">
              <Checkbox
                id="smtp-use-tls"
                checked={useTls}
                onCheckedChange={(checked) => form.setValue("smtp_use_tls", Boolean(checked), { shouldDirty: true })}
              />
              <label htmlFor="smtp-use-tls" className="text-sm font-medium text-foreground cursor-pointer select-none">
                Use TLS / STARTTLS encryption (recommended)
              </label>
            </div>
          </div>

          <div className="mt-5 space-y-3 border-t pt-4">
            <div className="flex flex-col gap-x-4 gap-y-2 sm:flex-row sm:items-center">
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="self-start"
                disabled={smtpDirty || smtpTest.isPending || saving}
                aria-describedby={describedBy("smtp-test-caption", smtpDirty && "smtp-test-hint")}
                onClick={() => smtpTest.mutate()}
              >
                {smtpTest.isPending ? (
                  <Spinner data-icon="inline-start" aria-hidden="true" />
                ) : (
                  <MailCheckIcon data-icon="inline-start" aria-hidden="true" />
                )}
                {smtpTest.isPending ? "Testing SMTP connection…" : "Test SMTP connection"}
              </Button>
              <div className="text-xs text-muted-foreground">
                <p id="smtp-test-caption">Tests saved SMTP credentials and sends a test message.</p>
                {smtpDirty && (
                  <p id="smtp-test-hint" className="font-medium text-foreground">
                    Save your changes first to test them.
                  </p>
                )}
              </div>
            </div>
            <SmtpTestStatus smtpTest={smtpTest} />
          </div>
        </div>
      </FieldGroup>
    </SettingsSection>
  );
}

function SmtpTestStatus({ smtpTest }: { smtpTest: SmtpTestMutation }) {
  let content: ReactNode = null;
  if (smtpTest.isPending) {
    content = <span className="sr-only">Testing SMTP connection…</span>;
  } else if (smtpTest.isSuccess) {
    const { ok, detail } = smtpTest.data;
    content = ok ? (
      <ResultLine tone="success" icon={CircleCheckIcon}>
        {detail || "SMTP connection verified successfully."}
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        {detail ? `SMTP check failed: ${detail}` : "SMTP check failed."}
      </ResultLine>
    );
  } else if (smtpTest.isError) {
    content = isStatus(smtpTest.error, 429) ? (
      <ResultLine tone="warning" icon={ClockIcon}>
        Too many test attempts. Wait a minute and try again.
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        Couldn't run the test: {errorMessage(smtpTest.error)}
      </ResultLine>
    );
  }
  return <div role="status">{content}</div>;
}

function ResultLine({ tone, icon: Icon, children }: { tone: Tone; icon: LucideIcon; children: ReactNode }) {
  return (
    <p className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-xs", TONE_CLASSES[tone])}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

