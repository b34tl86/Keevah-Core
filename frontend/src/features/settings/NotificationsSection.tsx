import type { UseMutationResult } from "@tanstack/react-query";
import { MailCheckIcon } from "lucide-react";
import { useFormState, useWatch, type UseFormReturn } from "react-hook-form";
import { TestResult } from "@/components/common/TestResult";
import { InfoTip } from "@/components/common/InfoTip";
import { FieldRow } from "@/components/common/FieldRow";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import type { SmtpTestResult, Tenant } from "@/types/api";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

export type EmailTestMutation = UseMutationResult<SmtpTestResult, Error, void>;

/** Who gets this organisation's call summaries. The email server itself is set on the System page. */
export function NotificationsSection({
  form,
  tenant,
  emailTest,
  saving,
}: {
  form: UseFormReturn<SettingsValues>;
  tenant: Tenant;
  emailTest: EmailTestMutation;
  saving: boolean;
}) {
  const { register } = form;
  const { errors } = form.formState;
  const { dirtyFields } = useFormState({ control: form.control, name: "notification_email" });
  const saved = tenant.notification_email;
  const changed = !!dirtyFields.notification_email;

  return (
    <SettingsSection
      id="notifications"
      title="Email summaries"
      description="When a call ends, email its summary, action items and any message taken."
      info="The email server itself is set up once, by a super admin, in Settings."
    >
      <FieldGroup>
        <FieldRow>
          <Field data-invalid={!!errors.notification_email}>
            <FieldLabel htmlFor="notification-email">Send call summaries to</FieldLabel>
            <Input
              id="notification-email"
              type="email"
              autoComplete="email"
              placeholder="reception@company.com"
              aria-invalid={!!errors.notification_email}
              aria-describedby={describedBy(
                "notification-email-description",
                errors.notification_email && "notification-email-error",
              )}
              {...register("notification_email")}
            />
            <FieldDescription id="notification-email-description">
              One address, such as a shared inbox. Leave blank to send no emails.
            </FieldDescription>
            <FieldError id="notification-email-error">{errors.notification_email?.message}</FieldError>
          </Field>

          <Field>
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="email-trigger">Which calls</FieldLabel>
              <InfoTip label="Which calls" id="email-trigger-description">
                A follow-up is a message taken, an action item, or a caller who hung up without speaking.
              </InfoTip>
            </div>
            <NativeSelect id="email-trigger" aria-describedby="email-trigger-description" {...register("email_trigger")}>
              <option value="all">Every call</option>
              <option value="action_required">Only calls that need a follow-up</option>
            </NativeSelect>
          </Field>
        </FieldRow>

        <TranscriptField form={form} />

        <div className="grid gap-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!saved || changed || emailTest.isPending || saving}
              aria-describedby="email-test-caption"
              onClick={() => emailTest.mutate()}
            >
              {emailTest.isPending ? (
                <Spinner data-icon="inline-start" aria-hidden="true" />
              ) : (
                <MailCheckIcon data-icon="inline-start" aria-hidden="true" />
              )}
              {emailTest.isPending ? "Sending…" : "Send a test email"}
            </Button>
            <p id="email-test-caption" className="text-xs text-muted-foreground">
              {changed
                ? "Save your changes first; the test goes to the saved address."
                : saved
                  ? `Goes to ${saved}.`
                  : "Add an address and save to send a test."}
            </p>
          </div>
          <TestResult test={emailTest} pending="Sending a test email…" failure="The test email wasn't sent" />
        </div>
      </FieldGroup>
    </SettingsSection>
  );
}

/** Off unless chosen: a transcript can carry a caller's personal details into a shared inbox. */
function TranscriptField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "email_include_transcript" }) ?? false;
  return (
    <Field orientation="horizontal" className="items-start gap-3">
      <Checkbox
        id="email-transcript"
        className="mt-0.5"
        checked={on}
        aria-describedby={describedBy("email-transcript-description", "email-transcript-more")}
        onCheckedChange={(checked) => form.setValue("email_include_transcript", checked === true, { shouldDirty: true })}
      />
      <div className="grid gap-1">
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="email-transcript" className="cursor-pointer">
            Include the transcript in summary emails
          </FieldLabel>
          <InfoTip label="Include the transcript in summary emails" id="email-transcript-more">
            The whole conversation is always in Call logs.
          </InfoTip>
        </div>
        <FieldDescription id="email-transcript-description">
          Off unless you need it: a transcript can hold callers&apos; personal details.
        </FieldDescription>
      </div>
    </Field>
  );
}
