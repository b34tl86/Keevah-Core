import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, CircleDashedIcon, CircleXIcon, RefreshCwIcon, TriangleAlertIcon, type LucideIcon } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { cn } from "cn";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import type { Tone } from "@/lib/status";
import { EmailSettingsSection } from "./EmailSettingsSection";
import {
  securityPolicyQuery,
  systemApi,
  systemKeys,
  systemStatusQuery,
  type CheckStatus,
  type ExternalCheck,
  type HealthCheck,
  type SecurityPolicy,
} from "./api";

const STATUS: Record<CheckStatus, { label: string; tone: Tone; icon: LucideIcon; iconClass: string }> = {
  ok: { label: "OK", tone: "success", icon: CircleCheckIcon, iconClass: "text-tone-success-fg" },
  warning: { label: "Needs attention", tone: "warning", icon: TriangleAlertIcon, iconClass: "text-tone-warning-fg" },
  error: { label: "Problem", tone: "danger", icon: CircleXIcon, iconClass: "text-destructive" },
  not_configured: { label: "Not set up", tone: "neutral", icon: CircleDashedIcon, iconClass: "text-muted-foreground" },
};

export function SystemPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        title="System"
        description="Health, version and platform-wide settings. Only super admins can see this page."
      />
      <HealthSection />
      <SecuritySection />
      <EmailSettingsSection />
    </div>
  );
}

function CheckRow({ check }: { check: HealthCheck }) {
  const info = STATUS[check.status] ?? STATUS.not_configured;
  const Icon = info.icon;
  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-5 shrink-0", info.iconClass)} />
      <div className="min-w-0 flex-1 text-sm">
        <div className="font-medium">{check.label}</div>
        <div className="text-muted-foreground">{check.detail}</div>
      </div>
      <ToneBadge tone={info.tone}>{info.label}</ToneBadge>
    </li>
  );
}

function HealthSection() {
  const status = useQuery(systemStatusQuery());
  return (
    <>
      <Section
        id="about"
        title="About"
        description="Set in the server's .env file; changing these needs a restart."
      >
        {status.isSuccess ? (
          <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">Version</dt>
              <dd className="font-medium tabular-nums">{status.data.version}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Environment</dt>
              <dd className="pt-0.5">
                <ToneBadge tone={status.data.environment === "production" ? "success" : "warning"}>
                  {status.data.environment === "production" ? "Production" : "Development"}
                </ToneBadge>
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Voice model</dt>
              <dd className="font-mono text-xs break-all">{status.data.live_model}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Summary model</dt>
              <dd className="font-mono text-xs break-all">{status.data.summary_model}</dd>
            </div>
          </dl>
        ) : status.isError ? null : (
          <Skeleton className="h-16" aria-hidden="true" />
        )}
      </Section>

      <Section
        id="health"
        title="Health checks"
        description="Checked live each time this page loads."
        action={
          <Button variant="outline" size="sm" disabled={status.isFetching} onClick={() => void status.refetch()}>
            {status.isFetching ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <RefreshCwIcon data-icon="inline-start" aria-hidden="true" />
            )}
            Check again
          </Button>
        }
      >
        {status.isError ? (
          <ErrorState error={status.error} title="Couldn't run the health checks" onRetry={() => void status.refetch()} />
        ) : status.isPending ? (
          <div className="space-y-3" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-10" />
            ))}
          </div>
        ) : (
          <ul aria-label="Health checks" className="divide-y">
            {status.data.checks.map((check) => (
              <CheckRow key={check.name} check={check} />
            ))}
          </ul>
        )}
        <div className="mt-6 border-t pt-4">
          <h3 className="text-sm font-medium">Outside services</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            These call Gemini or Asterisk and take a few seconds, so they only run when you ask.
          </p>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <ExternalCheckPanel target="gemini" label="Check Gemini models" />
            <ExternalCheckPanel target="asterisk" label="Check Asterisk manager" />
          </div>
        </div>
      </Section>
    </>
  );
}

function ExternalCheckPanel({ target, label }: { target: ExternalCheck; label: string }) {
  const run = useMutation({ mutationFn: () => systemApi.runCheck(target), meta: { handlesErrors: true } });
  return (
    <div className="rounded-lg border p-3">
      <Button variant="outline" size="sm" disabled={run.isPending} onClick={() => run.mutate()}>
        {run.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {run.isPending ? "Checking…" : label}
      </Button>
      <div aria-live="polite" className="mt-3">
        {run.isError ? (
          <p className="text-sm text-destructive">{errorMessage(run.error)}</p>
        ) : run.isSuccess ? (
          <ul aria-label={`${label} results`} className="divide-y">
            {run.data.checks.map((check) => (
              <CheckRow key={check.name} check={check} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Not checked yet.</p>
        )}
      </div>
    </div>
  );
}

// Number inputs hold text; validate it as text (like the PBX port in Reception settings), then convert.
const wholeNumber = (min: number, max: number, rangeMessage: string) =>
  z
    .string()
    .trim()
    .min(1, "Enter a number.")
    .refine((v) => /^\d+$/.test(v), "Use a whole number.")
    .refine((v) => Number(v) >= min && Number(v) <= max, rangeMessage);
const policySchema = z.object({
  lockout_threshold: wholeNumber(3, 50, "Use a number from 3 to 50."),
  lockout_minutes: wholeNumber(1, 1440, "Use a number from 1 to 1440 (24 hours)."),
});
type PolicyInput = z.infer<typeof policySchema>;
const POLICY_FIELDS = ["lockout_threshold", "lockout_minutes"] as const;
const toInput = (p: SecurityPolicy): PolicyInput => ({
  lockout_threshold: String(p.lockout_threshold),
  lockout_minutes: String(p.lockout_minutes),
});

function SecuritySection() {
  const policy = useQuery(securityPolicyQuery());
  return (
    <Section
      id="security"
      title="Sign-in security"
      description="Locks an account after repeated wrong passwords, on top of the per-address limit of 5 attempts a minute."
    >
      {policy.isError ? (
        <ErrorState error={policy.error} title="Couldn't load the policy" onRetry={() => void policy.refetch()} />
      ) : policy.isPending ? (
        <Skeleton className="h-32" aria-hidden="true" />
      ) : (
        <PolicyForm saved={policy.data} />
      )}
    </Section>
  );
}

function PolicyForm({ saved }: { saved: SecurityPolicy }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<PolicyInput>({
    resolver: zodResolver(policySchema),
    mode: "onTouched",
    defaultValues: toInput(saved),
  });
  const { errors, isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  useEffect(() => form.reset(toInput(saved)), [form, saved]);

  const save = useMutation({
    mutationFn: systemApi.savePolicy,
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(systemKeys.policy, updated);
      form.reset(toInput(updated));
      toast.success("Sign-in security saved. It applies from the next sign-in attempt.");
    },
    onError: (error) => {
      setFormError(
        isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, POLICY_FIELDS) : errorMessage(error),
      );
    },
  });
  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    // The policy is saved whole; fields this form doesn't show keep their saved values.
    save.mutate({ ...saved, lockout_threshold: Number(values.lockout_threshold), lockout_minutes: Number(values.lockout_minutes) });
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <FormError message={formError} />
      <FieldGroup className="grid gap-4 sm:grid-cols-2">
        <Field data-invalid={!!errors.lockout_threshold}>
          <FieldLabel htmlFor={`${id}-threshold`}>Wrong passwords before locking</FieldLabel>
          <Input
            id={`${id}-threshold`}
            type="number"
            inputMode="numeric"
            min={3}
            max={50}
            className="max-w-32 tabular-nums"
            aria-invalid={!!errors.lockout_threshold}
            aria-describedby={`${id}-threshold-hint${errors.lockout_threshold ? ` ${id}-threshold-error` : ""}`}
            {...form.register("lockout_threshold")}
          />
          <FieldDescription id={`${id}-threshold-hint`}>3 to 50 attempts on one account.</FieldDescription>
          <FieldError id={`${id}-threshold-error`}>{errors.lockout_threshold?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.lockout_minutes}>
          <FieldLabel htmlFor={`${id}-minutes`}>Within, and locked for (minutes)</FieldLabel>
          <Input
            id={`${id}-minutes`}
            type="number"
            inputMode="numeric"
            min={1}
            max={1440}
            className="max-w-32 tabular-nums"
            aria-invalid={!!errors.lockout_minutes}
            aria-describedby={`${id}-minutes-hint${errors.lockout_minutes ? ` ${id}-minutes-error` : ""}`}
            {...form.register("lockout_minutes")}
          />
          <FieldDescription id={`${id}-minutes-hint`}>
            The lock lifts once the failures are older than this. A successful sign-in resets the count.
          </FieldDescription>
          <FieldError id={`${id}-minutes-error`}>{errors.lockout_minutes?.message}</FieldError>
        </Field>
      </FieldGroup>
      <p className="text-sm text-muted-foreground">
        Unknown emails lock the same way, so the answer never reveals which accounts exist. Every change is recorded in
        the audit log.
      </p>
      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save"}
        </Button>
        <Button type="button" variant="outline" disabled={!isDirty || save.isPending} onClick={() => form.reset(toInput(saved))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
