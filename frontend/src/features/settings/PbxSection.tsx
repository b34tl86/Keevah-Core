import type { UseMutationResult } from "@tanstack/react-query";
import { PlugZapIcon } from "lucide-react";
import { useFormState, useWatch, type UseFormReturn } from "react-hook-form";
import { PasswordInput } from "@/components/common/PasswordInput";
import { InfoTip } from "@/components/common/InfoTip";
import { TestResult } from "@/components/common/TestResult";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import type { PbxTestDraft, PbxTestResult, Tenant } from "@/types/api";
import { describedBy, PBX_FIELDS, suggestedWiring, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

export type PbxTestMutation = UseMutationResult<PbxTestResult, Error, PbxTestDraft | undefined>;

export function PbxSection({
  form,
  tenant,
  isSuper,
  pbxTest,
  saving,
}: {
  form: UseFormReturn<SettingsValues>;
  tenant: Tenant;
  isSuper: boolean;
  pbxTest: PbxTestMutation;
  saving: boolean;
}) {
  const { register } = form;
  const { errors } = form.formState;
  const { dirtyFields } = useFormState({ control: form.control, name: [...PBX_FIELDS] });
  const pbxDirty = PBX_FIELDS.some((name) => dirtyFields[name]);

  const handleTest = async () => {
    if (pbxDirty) {
      const valid = await form.trigger([...PBX_FIELDS]);
      if (!valid) return;

      const values = form.getValues();
      const draft: PbxTestDraft = {
        pbx_host: values.pbx_host,
        pbx_port: values.pbx_port ? Number(values.pbx_port) : undefined,
        ami_username: values.ami_username,
        ami_password: values.ami_password || undefined,
      };
      pbxTest.mutate(draft);
    } else {
      pbxTest.mutate();
    }
  };

  return (
    <SettingsSection
      id="pbx"
      title="PBX connection"
      info="Asterisk Manager Interface (AMI) login on your Grandstream UCM or Yeastar PBX."
    >
      <div className="grid gap-5 sm:grid-cols-3">
        <Field data-invalid={!!errors.pbx_host} className="sm:col-span-2">
          <FieldLabel htmlFor="pbx-host">PBX host / IP</FieldLabel>
          <Input
            id="pbx-host"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="192.168.1.10"
            className="font-mono"
            aria-invalid={!!errors.pbx_host}
            aria-describedby={describedBy(errors.pbx_host && "pbx-host-error")}
            {...register("pbx_host")}
          />
          <FieldError id="pbx-host-error">{errors.pbx_host?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.pbx_port}>
          <FieldLabel htmlFor="pbx-port">AMI port</FieldLabel>
          <Input
            id="pbx-port"
            type="number"
            inputMode="numeric"
            min={1}
            max={65535}
            className="font-mono"
            aria-invalid={!!errors.pbx_port}
            aria-describedby={describedBy("pbx-port-description", errors.pbx_port && "pbx-port-error")}
            {...register("pbx_port")}
          />
          <FieldDescription id="pbx-port-description">Usually 7777 on Grandstream UCM, 5038 on Yeastar.</FieldDescription>
          <FieldError id="pbx-port-error">{errors.pbx_port?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.ami_username}>
          <FieldLabel htmlFor="ami-username">AMI username</FieldLabel>
          <Input
            id="ami-username"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={!!errors.ami_username}
            aria-describedby={describedBy(errors.ami_username && "ami-username-error")}
            {...register("ami_username")}
          />
          <FieldError id="ami-username-error">{errors.ami_username?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.ami_password} className="sm:col-span-2">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="ami-password">AMI password</FieldLabel>
            <InfoTip label="AMI password" id="ami-password-description">Stored encrypted.</InfoTip>
          </div>
          <PasswordInput
            id="ami-password"
            autoComplete="new-password"
            placeholder="Leave blank to keep the current password"
            aria-invalid={!!errors.ami_password}
            aria-describedby={describedBy("ami-password-description", errors.ami_password && "ami-password-error")}
            {...register("ami_password")}
          />
          <FieldError id="ami-password-error">{errors.ami_password?.message}</FieldError>
        </Field>
      </div>

      <div className="mt-6 space-y-3 border-t pt-4">
        <div className="flex flex-col gap-x-4 gap-y-2 sm:flex-row sm:items-center">
          <Button
            type="button"
            variant="outline"
            className="self-start"
            disabled={pbxTest.isPending || saving}
            aria-describedby="pbx-test-caption"
            onClick={() => void handleTest()}
          >
            {pbxTest.isPending ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <PlugZapIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {pbxTest.isPending ? "Connecting to the PBX…" : "Test connection"}
          </Button>
          <div className="text-sm text-muted-foreground">
            <p id="pbx-test-caption">
              {pbxDirty
                ? "Tests what you've typed, without saving it."
                : "Tests the saved connection: AMI login and a ping."}
            </p>
          </div>
        </div>
        <TestResult
          test={pbxTest}
          pending="Connecting to the PBX…"
          success="Connected — AMI login and ping succeeded."
          failure="Connection failed"
        />
      </div>

      {isSuper && <WiringFields form={form} tenant={tenant} />}
    </SettingsSection>
  );
}

const WIRING = [
  {
    name: "asterisk_trunk",
    id: "asterisk-trunk",
    label: "Trunk name",
    description: "The PJSIP endpoint on Keevah's Asterisk that carries this organisation's calls, such as acme-pbx.",
  },
  {
    name: "asterisk_context",
    id: "asterisk-context",
    label: "Route name",
    description: "The dialplan context those calls go to, such as from-acme.",
  },
] as const;

/** The extension Keevah's Asterisk registers to the PBX as, and its SIP password (write-only: blank keeps it). */
function SipLoginFields({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const { errors } = form.formState;
  return (
    <div className="grid gap-5 sm:grid-cols-3">
      <Field data-invalid={!!errors.sip_extension}>
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="sip-extension">AI receptionist&apos;s extension</FieldLabel>
          <InfoTip label="AI receptionist's extension" id="sip-extension-description">
            The PBX extension the AI answers on.
          </InfoTip>
        </div>
        <Input
          id="sip-extension"
          inputMode="numeric"
          autoComplete="off"
          placeholder="8000"
          className="font-mono"
          aria-invalid={!!errors.sip_extension}
          aria-describedby={describedBy("sip-extension-description", errors.sip_extension && "sip-extension-error")}
          {...form.register("sip_extension")}
        />
        <FieldError id="sip-extension-error">{errors.sip_extension?.message}</FieldError>
      </Field>
      <Field data-invalid={!!errors.sip_password} className="sm:col-span-2">
        <FieldLabel htmlFor="sip-password">SIP password</FieldLabel>
        <PasswordInput
          id="sip-password"
          autoComplete="new-password"
          placeholder={tenant.has_sip_password ? "Leave blank to keep the current password" : undefined}
          aria-invalid={!!errors.sip_password}
          aria-describedby={describedBy("sip-password-description", errors.sip_password && "sip-password-error")}
          {...form.register("sip_password")}
        />
        <FieldDescription id="sip-password-description">
          {tenant.has_sip_password ? "Saved, encrypted." : "The extension's password, as set on the PBX."}
        </FieldDescription>
        <FieldError id="sip-password-error">{errors.sip_password?.message}</FieldError>
      </Field>
    </div>
  );
}

/**
 * Super admins only (the API refuses anyone else): which trunk and route on Keevah's own Asterisk belong to this
 * organisation. Empty names stay empty: the subdomain's names (acme-pbx, from-acme) are only suggested, as
 * placeholders and a button that fills both in as unsaved changes. A guess is never saved by a save for another
 * reason, since once both names are set the line is watched.
 */
function WiringFields({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const { errors } = form.formState;
  const values = useWatch({ control: form.control, name: ["asterisk_trunk", "asterisk_context"] });
  const suggested = suggestedWiring(tenant.subdomain);
  const canSuggest =
    !!suggested.asterisk_trunk && !!suggested.asterisk_context && values.every((value) => !value.trim());

  const fillSuggested = () => {
    for (const { name } of WIRING) form.setValue(name, suggested[name], { shouldDirty: true, shouldValidate: true });
    // The button goes once both are filled in: carry on from the first of them.
    form.setFocus("asterisk_trunk");
  };

  return (
    <div className="mt-6 space-y-4 border-t pt-4">
      <div className="flex items-center gap-1">
        <h3 className="text-sm font-semibold">Phone system wiring</h3>
        <InfoTip label="Phone system wiring">
          Only super admins see and change these. Saving sets up the trunk and route; no two organisations can share
          either.
        </InfoTip>
      </div>
      {/* What has to be done on the PBX itself: without it no call reaches Keevah, so it stays in view. */}
      <p className="max-w-[65ch] text-sm text-muted-foreground">
        Keevah&apos;s Asterisk signs in to the PBX as the AI receptionist&apos;s extension: on the PBX, add it as an
        ordinary SIP extension and send inbound calls to it.
      </p>
      <SipLoginFields form={form} tenant={tenant} />
      <div className="grid gap-5 sm:grid-cols-2">
        {WIRING.map(({ name, id, label, description }, i) => {
          const error = errors[name]?.message;
          const isSuggestion = !tenant[name] && !!values[i] && values[i] === suggested[name];
          return (
            <Field key={name} data-invalid={!!error}>
              <div className="flex items-center gap-1">
                <FieldLabel htmlFor={id}>{label}</FieldLabel>
                <InfoTip label={label} id={`${id}-description`}>
                  {description}
                </InfoTip>
              </div>
              <Input
                id={id}
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                placeholder={suggested[name] || undefined}
                className="font-mono"
                aria-invalid={!!error}
                aria-describedby={describedBy(
                  `${id}-description`,
                  isSuggestion && `${id}-suggested`,
                  error && `${id}-error`,
                )}
                {...form.register(name)}
              />
              {isSuggestion && (
                <FieldDescription id={`${id}-suggested`}>Suggested from the subdomain. Not saved yet.</FieldDescription>
              )}
              <FieldError id={`${id}-error`}>{error}</FieldError>
            </Field>
          );
        })}
      </div>
      {canSuggest && (
        <div className="flex flex-col gap-x-4 gap-y-2 sm:flex-row sm:items-center">
          <Button
            type="button"
            variant="outline"
            className="self-start"
            aria-describedby="wiring-suggestion"
            onClick={fillSuggested}
          >
            Use suggested names
          </Button>
          <p id="wiring-suggestion" className="text-sm text-muted-foreground">
            From the subdomain: <span className="font-mono">{suggested.asterisk_trunk}</span> and{" "}
            <span className="font-mono">{suggested.asterisk_context}</span>.
          </p>
        </div>
      )}
    </div>
  );
}
