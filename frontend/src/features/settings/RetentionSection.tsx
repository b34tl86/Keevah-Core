import { TriangleAlertIcon } from "lucide-react";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { InfoTip } from "@/components/common/InfoTip";
import { ACTIVITY_VIEW_PERIODS, describedBy, retentionChoices, retentionLabel, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

export function RetentionSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const chosen = Number(useWatch({ control: form.control, name: "retention_days" })) || null;
  const saved = Number(form.formState.defaultValues?.retention_days) || null;
  // Only a shorter period than before deletes anything; say so before it's saved.
  const deletes = chosen !== null && (saved === null || chosen < saved);

  return (
    <SettingsSection
      id="retention"
      title="Data retention"
      description="How long call logs, transcripts and AI summaries are kept. Older calls are deleted automatically, and each deletion is recorded in the audit log."
    >
      <FieldGroup>
        <Field className="[&>*:not([data-slot=field-description])]:max-w-sm">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="retention-days">Keep call history for</FieldLabel>
            <InfoTip label="Keep call history for" id="retention-days-description">
              Calls are checked once an hour. Audit log entries are kept regardless.
            </InfoTip>
          </div>
          <NativeSelect
            id="retention-days"
            aria-describedby={describedBy("retention-days-description", deletes && "retention-days-warning")}
            {...form.register("retention_days")}
          >
            <option value="">Forever</option>
            {retentionChoices(saved).map((days) => (
              <option key={days} value={String(days)}>
                {retentionLabel(days)}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field className="[&>*:not([data-slot=field-description])]:max-w-sm">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="activity-view-days">Keep records of who opened calls for</FieldLabel>
            <InfoTip label="Keep records of who opened calls for" id="activity-view-days-description">
              Only the Audit log lines saying who opened a call or its transcript are removed, once an hour. Every other line is kept.
            </InfoTip>
          </div>
          <NativeSelect
            id="activity-view-days"
            aria-describedby="activity-view-days-description"
            {...form.register("activity_view_days")}
          >
            {ACTIVITY_VIEW_PERIODS.map(([days, label]) => (
              <option key={days} value={String(days)}>
                {label}
              </option>
            ))}
            <option value="">Keep them</option>
          </NativeSelect>
        </Field>
        {deletes && (
          <Alert id="retention-days-warning" className="max-w-xl">
            <TriangleAlertIcon aria-hidden="true" />
            <AlertDescription>
              After you save, calls older than {retentionLabel(chosen)} are deleted within the
              hour. Deleted calls can't be recovered.
            </AlertDescription>
          </Alert>
        )}
      </FieldGroup>
    </SettingsSection>
  );
}
