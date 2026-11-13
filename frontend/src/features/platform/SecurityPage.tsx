import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { securityPolicyQuery, systemApi, systemKeys, type SecurityPolicy } from "@/features/system/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import { PAGE_COLUMN } from "@/components/common/layout";
import { InfoTip } from "@/components/common/InfoTip";

const whole = (min: number, max: number) =>
  z
    .string()
    .trim()
    .refine((v) => /^\d{1,4}$/.test(v) && Number(v) >= min && Number(v) <= max, `Use a whole number from ${min} to ${max}.`);

const schema = z.object({
  lockout_threshold: whole(3, 50),
  lockout_minutes: whole(1, 1440),
  password_min_length: whole(8, 64),
  password_require_mix: z.boolean(),
  require_two_step_for_admins: z.boolean(),
  access_minutes: whole(5, 240),
  session_days: whole(1, 90),
});
type Values = z.infer<typeof schema>;
type BooleanField = "password_require_mix" | "require_two_step_for_admins";
type NumberField = Exclude<keyof Values, BooleanField>;
const FIELDS = Object.keys(schema.shape) as Array<keyof Values>;

const toValues = (p: SecurityPolicy): Values => ({
  lockout_threshold: String(p.lockout_threshold),
  lockout_minutes: String(p.lockout_minutes),
  password_min_length: String(p.password_min_length),
  password_require_mix: p.password_require_mix,
  require_two_step_for_admins: p.require_two_step_for_admins,
  access_minutes: String(p.access_minutes),
  session_days: String(p.session_days),
});

export function SecurityPage() {
  const policy = useQuery(securityPolicyQuery());
  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader
        title="Sign-in security"
        description="Rules for every account on the platform. Each applies from the next sign-in or password change, and every change is recorded in the audit log."
      />
      {policy.isError ? (
        <ErrorState error={policy.error} title="Couldn't load the rules" onRetry={() => void policy.refetch()} />
      ) : policy.isPending ? (
        <Skeleton className="h-96" aria-hidden="true" />
      ) : (
        <PolicyForm saved={policy.data} />
      )}
    </div>
  );
}

function PolicyForm({ saved }: { saved: SecurityPolicy }) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const formErrorRef = useRef<HTMLDivElement>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(saved) });
  const { isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  useEffect(() => form.reset(toValues(saved)), [form, saved]);
  // Save sits at the foot of the form, so bring a refusal (such as two-step required before you have it) into view.
  useEffect(() => {
    if (formError) formErrorRef.current?.scrollIntoView({ block: "start" });
  }, [formError]);

  const save = useMutation({
    mutationFn: systemApi.savePolicy,
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(systemKeys.policy, updated);
      form.reset(toValues(updated));
      toast.success("Sign-in security saved.");
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, FIELDS) : errorMessage(error));
    },
  });
  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate({
      lockout_threshold: Number(v.lockout_threshold),
      lockout_minutes: Number(v.lockout_minutes),
      password_min_length: Number(v.password_min_length),
      password_require_mix: v.password_require_mix,
      require_two_step_for_admins: v.require_two_step_for_admins,
      access_minutes: Number(v.access_minutes),
      session_days: Number(v.session_days),
    });
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      <div ref={formErrorRef} className="scroll-mt-20 empty:hidden">
        <FormError message={formError} />
      </div>
      <Section
        id="lockout"
        title="Wrong passwords"
        info={
          <>
            <p>Locks an account after repeated wrong passwords, on top of the limit of 5 attempts a minute from one address.</p>
            <p className="mt-2">Unknown emails lock the same way, so the answer never reveals which accounts exist.</p>
          </>
        }
      >
        <FieldGroup className="grid gap-6 sm:grid-cols-2">
          <NumberInput form={form} name="lockout_threshold" label="Lock an account after" unit="wrong passwords" range="3 to 50." />
          <NumberInput
            form={form}
            name="lockout_minutes"
            label="Within, and locked for"
            unit="minutes"
            info="The lock lifts once the failures are older than this. A successful sign-in resets the count."
          />
        </FieldGroup>
      </Section>

      <Section id="passwords" title="Passwords" info="Applies to new passwords, set by anyone, from now on.">
        <FieldGroup className="grid gap-6">
          <NumberInput form={form} name="password_min_length" label="At least" unit="characters" range="8 to 64." />
          <PolicyCheckbox
            form={form}
            name="password_require_mix"
            label="Require upper and lower case, a digit and a symbol"
            help="Turn this off to allow long passphrases made of plain words."
          />
        </FieldGroup>
      </Section>

      <Section id="two-step" title="Two-step sign-in">
        <PolicyCheckbox
          form={form}
          name="require_two_step_for_admins"
          label="Require two-step sign-in for admins and super admins"
          help="They'll need a code from an authenticator app after their password. Anyone without it set up is signed out within a few minutes and asked to set it up at their next sign-in. Viewers can still turn it on for themselves."
        />
      </Section>

      <Section id="sessions" title="Staying signed in">
        <FieldGroup className="grid gap-6 sm:grid-cols-2">
          <NumberInput
            form={form}
            name="session_days"
            label="Keep a device signed in for"
            unit="days"
            range="1 to 90."
            info="After this, people sign in again on that device."
          />
          <NumberInput
            form={form}
            name="access_minutes"
            label="Renew the sign-in every"
            unit="minutes"
            range="5 to 240."
            info="The app renews it quietly while it's open."
          />
        </FieldGroup>
      </Section>

      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save"}
        </Button>
        <Button type="button" variant="outline" disabled={!isDirty || save.isPending} onClick={() => form.reset(toValues(saved))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** A number with its unit, the range it takes on the same line, and anything more behind a "?" beside the label. */
function NumberInput({
  form,
  name,
  label,
  unit,
  range,
  info,
}: {
  form: UseFormReturn<Values>;
  name: NumberField;
  label: string;
  unit: string;
  range?: string;
  info?: string;
}) {
  const error = form.formState.errors[name]?.message;
  const id = `policy-${name}`;
  const describedBy = [range && `${id}-help`, info && `${id}-more`, error && `${id}-error`].filter(Boolean).join(" ");
  return (
    <Field data-invalid={!!error}>
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
        {info && (
          <InfoTip label={label} id={`${id}-more`}>
            {info}
          </InfoTip>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Input
          id={id}
          inputMode="numeric"
          className="w-24 tabular-nums"
          aria-invalid={!!error}
          aria-describedby={describedBy || undefined}
          {...form.register(name)}
        />
        <span className="text-sm text-muted-foreground">{unit}</span>
        {range && (
          <>
            <span aria-hidden="true" className="text-sm text-muted-foreground">
              ·
            </span>
            <span id={`${id}-help`} className="text-sm text-muted-foreground">
              {range}
            </span>
          </>
        )}
      </div>
      <FieldError id={`${id}-error`}>{error}</FieldError>
    </Field>
  );
}

function PolicyCheckbox({
  form,
  name,
  label,
  help,
}: {
  form: UseFormReturn<Values>;
  name: BooleanField;
  label: string;
  help: string;
}) {
  const checked = useWatch({ control: form.control, name });
  const id = `policy-${name}`;
  return (
    <Field orientation="horizontal" className="items-start gap-3">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={checked}
        aria-describedby={`${id}-help`}
        onCheckedChange={(v) => form.setValue(name, v === true, { shouldDirty: true })}
      />
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor={id} className="cursor-pointer">
          {label}
        </FieldLabel>
        <InfoTip label={label} id={`${id}-help`}>
          {help}
        </InfoTip>
      </div>
    </Field>
  );
}
