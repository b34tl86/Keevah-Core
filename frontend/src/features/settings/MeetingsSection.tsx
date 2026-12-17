import { useWatch, type UseFormReturn } from "react-hook-form";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

const PEOPLE = [3, 4, 5, 6, 7, 8, 9, 10];
const NOTES_MINUTES = [10, 15, 20, 30, 45, 60];

/** Staff bring colleagues, departments and outside numbers into a live call (#57). */
export function MeetingsSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "meetings_enabled" }) ?? false;
  const error = form.formState.errors.meetings_enabled?.message;

  return (
    <SettingsSection
      id="meetings"
      title="Meetings"
      description="Staff can add colleagues, departments and outside numbers to a live call from the dashboard. Each person counts as a call while they're on the line."
    >
      <div className="grid gap-6">
        <Field orientation="horizontal" data-invalid={!!error} className="items-start gap-3">
          <Checkbox
            id="meetings-enabled"
            className="mt-0.5"
            checked={on}
            aria-invalid={!!error}
            aria-describedby={describedBy(error && "meetings-enabled-error")}
            onCheckedChange={(checked) => form.setValue("meetings_enabled", checked === true, { shouldDirty: true })}
          />
          <div className="grid gap-1">
            <FieldLabel htmlFor="meetings-enabled" className="cursor-pointer">
              Meetings
            </FieldLabel>
            <FieldError id="meetings-enabled-error">{error}</FieldError>
          </div>
        </Field>

        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
          <FieldLabel htmlFor="meetings-max-people">People per meeting</FieldLabel>
          <NativeSelect id="meetings-max-people" {...form.register("meetings_max_people")}>
            {PEOPLE.map((n) => (
              <option key={n} value={String(n)}>
                {n}
              </option>
            ))}
          </NativeSelect>
        </Field>

        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
          <FieldLabel htmlFor="meetings-notes-minutes">Longest time Keeva takes notes</FieldLabel>
          <NativeSelect id="meetings-notes-minutes" {...form.register("meetings_notes_minutes")}>
            {NOTES_MINUTES.map((n) => (
              <option key={n} value={String(n)}>
                {n} minutes
              </option>
            ))}
            <option value="0">Until the meeting ends</option>
          </NativeSelect>
        </Field>
      </div>
    </SettingsSection>
  );
}
