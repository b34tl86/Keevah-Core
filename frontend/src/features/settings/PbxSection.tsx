import type { UseMutationResult } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import { CircleCheckIcon, CircleXIcon, ClockIcon, EyeIcon, EyeOffIcon, PlugZapIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useFormState, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import type { PbxTestResult } from "@/types/api";
import { describedBy, PBX_FIELDS, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

export type PbxTestMutation = UseMutationResult<PbxTestResult, Error, void>;

export function PbxSection({
  form,
  pbxTest,
  saving,
}: {
  form: UseFormReturn<SettingsValues>;
  pbxTest: PbxTestMutation;
  saving: boolean;
}) {
  const { register } = form;
  const { errors } = form.formState;
  const { dirtyFields } = useFormState({ control: form.control, name: [...PBX_FIELDS] });
  const pbxDirty = PBX_FIELDS.some((name) => dirtyFields[name]);
  const [showPassword, setShowPassword] = useState(false);

  return (
    <SettingsSection
      id="pbx"
      title="PBX connection"
      description="Asterisk Manager Interface (AMI) login on your Grandstream UCM or Yeastar PBX."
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
          <FieldLabel htmlFor="ami-password">AMI password</FieldLabel>
          <div className="relative">
            <Input
              id="ami-password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              placeholder="Leave blank to keep the current password"
              className="pr-10"
              aria-invalid={!!errors.ami_password}
              aria-describedby={describedBy("ami-password-description", errors.ami_password && "ami-password-error")}
              {...register("ami_password")}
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
          <FieldDescription id="ami-password-description">Stored encrypted.</FieldDescription>
          <FieldError id="ami-password-error">{errors.ami_password?.message}</FieldError>
        </Field>
      </div>

      <div className="mt-6 space-y-3 border-t pt-4">
        <div className="flex flex-col gap-x-4 gap-y-2 sm:flex-row sm:items-center">
          <Button
            type="button"
            variant="outline"
            className="self-start"
            disabled={pbxDirty || pbxTest.isPending || saving}
            aria-describedby={describedBy("pbx-test-caption", pbxDirty && "pbx-test-hint")}
            onClick={() => pbxTest.mutate()}
          >
            {pbxTest.isPending ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <PlugZapIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {pbxTest.isPending ? "Connecting to the PBX…" : "Test saved connection"}
          </Button>
          <div className="text-sm text-muted-foreground">
            <p id="pbx-test-caption">Tests the settings last saved, not unsaved edits.</p>
            {pbxDirty && (
              <p id="pbx-test-hint" className="font-medium text-foreground">
                Save your changes first to test them.
              </p>
            )}
          </div>
        </div>
        <PbxTestStatus pbxTest={pbxTest} />
      </div>
    </SettingsSection>
  );
}

/** Always mounted, so the result is announced when it arrives. */
function PbxTestStatus({ pbxTest }: { pbxTest: PbxTestMutation }) {
  let content: ReactNode = null;
  if (pbxTest.isPending) {
    content = <span className="sr-only">Connecting to the PBX…</span>;
  } else if (pbxTest.isSuccess) {
    const { ok, detail } = pbxTest.data;
    content = ok ? (
      <ResultLine tone="success" icon={CircleCheckIcon}>
        Connected — AMI login and ping succeeded.
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        {detail ? `Connection failed: ${detail}` : "Connection failed."}
      </ResultLine>
    );
  } else if (pbxTest.isError) {
    content = isStatus(pbxTest.error, 429) ? (
      <ResultLine tone="warning" icon={ClockIcon}>
        Too many tests. Wait a minute and try again.
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        Couldn't run the test: {errorMessage(pbxTest.error)}
      </ResultLine>
    );
  }
  return <div role="status">{content}</div>;
}

function ResultLine({ tone, icon: Icon, children }: { tone: Tone; icon: LucideIcon; children: ReactNode }) {
  return (
    <p className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-sm", TONE_CLASSES[tone])}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}
