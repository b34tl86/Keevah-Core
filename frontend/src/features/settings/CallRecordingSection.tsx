import { useWatch, type UseFormReturn } from "react-hook-form";
import { useUser } from "@/auth/auth";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { humanize } from "@/lib/format";
import type { Tenant } from "@/types/api";
import { canEditField, describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

const KEEP: Array<[string, string]> = [
  ["30", "30 days"],
  ["90", "90 days"],
  ["180", "180 days"],
  ["365", "365 days"],
  ["", "Until deleted"],
];

/** Records the Keeva part of each call (#32); the card is read-only without recordings.manage. */
export function CallRecordingSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const me = useUser();
  const editable = canEditField(me, "call_recording_enabled");
  const on = useWatch({ control: form.control, name: "call_recording_enabled" }) ?? false;
  const inBackups = useWatch({ control: form.control, name: "call_recording_in_backups" }) ?? true;
  const excluded = useWatch({ control: form.control, name: "call_recording_excluded_departments" }) ?? [];
  const error = form.formState.errors.call_recording_enabled?.message;
  // A department that was excluded and has since gone is still listed, so it can be unticked.
  const saved = Object.keys(tenant.department_extensions ?? {});
  const departments = [...saved, ...excluded.filter((name) => !saved.includes(name))];

  const toggleDepartment = (name: string, checked: boolean) =>
    form.setValue(
      "call_recording_excluded_departments",
      checked ? [...excluded.filter((d) => d !== name), name] : excluded.filter((d) => d !== name),
      { shouldDirty: true },
    );

  return (
    <SettingsSection
      id="call-recording"
      title="Call recording"
      description="Keeva records its part of each call, so you can listen back. Recordings are encrypted and deleted automatically."
    >
      <div className="grid gap-6">
        <Field orientation="horizontal" data-invalid={!!error} className="items-start gap-3">
          <Checkbox
            id="call-recording-enabled"
            className="mt-0.5"
            checked={on}
            disabled={!editable}
            aria-invalid={!!error}
            aria-describedby={describedBy(error && "call-recording-enabled-error")}
            onCheckedChange={(checked) => {
              form.clearErrors("call_recording_enabled");
              form.setValue("call_recording_enabled", checked === true, { shouldDirty: true });
            }}
          />
          <div className="grid gap-1">
            <FieldLabel htmlFor="call-recording-enabled" className="cursor-pointer">
              Record calls
            </FieldLabel>
            <FieldError id="call-recording-enabled-error">{error}</FieldError>
          </div>
        </Field>

        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
          <FieldLabel htmlFor="call-recording-keep-days">Keep recordings for</FieldLabel>
          <NativeSelect id="call-recording-keep-days" disabled={!editable} {...form.register("call_recording_keep_days")}>
            {KEEP.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
        </Field>

        {departments.length > 0 && (
          <fieldset className="grid gap-3" disabled={!editable}>
            <legend className="mb-1 text-sm font-medium">Don't record these departments</legend>
            {departments.map((name) => (
              <Field key={name} orientation="horizontal" className="items-center gap-3">
                <Checkbox
                  id={`call-recording-skip-${name}`}
                  checked={excluded.includes(name)}
                  onCheckedChange={(checked) => toggleDepartment(name, checked === true)}
                />
                <FieldLabel htmlFor={`call-recording-skip-${name}`} className="cursor-pointer">
                  {humanize(name)}
                </FieldLabel>
              </Field>
            ))}
          </fieldset>
        )}

        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id="call-recording-in-backups"
            className="mt-0.5"
            checked={inBackups}
            disabled={!editable}
            onCheckedChange={(checked) => form.setValue("call_recording_in_backups", checked === true, { shouldDirty: true })}
          />
          <FieldLabel htmlFor="call-recording-in-backups" className="cursor-pointer">
            Include recordings in backups
          </FieldLabel>
        </Field>
      </div>
    </SettingsSection>
  );
}
