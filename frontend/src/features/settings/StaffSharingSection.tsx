// Who on the staff directory "Email this call to a member" offers: nobody, staff at the organisation's own domains
// (the default), or everyone with an address. Only settings.sharing shows this card; the API checks it too.
import { TriangleAlertIcon } from "lucide-react";
import type { UseFormReturn } from "react-hook-form";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { STAFF_SHARE_MODES } from "./staff-sharing";

export function StaffSharingSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  return (
    <SettingsSection
      id="staff-sharing"
      title="Who calls can be emailed to"
      description="Who on the staff directory “Email this call to a member” offers. Members can always be sent a call."
    >
      <fieldset className="grid gap-2">
        <legend className="sr-only">Who calls can be emailed to</legend>
        {STAFF_SHARE_MODES.map((mode) => {
          const id = `staff-share-mode-${mode.value}`;
          return (
            <label
              key={mode.value}
              className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 sm:min-h-0"
            >
              <input
                type="radio"
                value={mode.value}
                aria-labelledby={`${id}-label`}
                aria-describedby={describedBy(`${id}-hint`, mode.warning && `${id}-warning`)}
                className="mt-0.5 size-4 shrink-0 accent-primary"
                {...form.register("staff_share_mode")}
              />
              <span className="grid min-w-0 gap-0.5">
                <span id={`${id}-label`} className="text-sm font-medium">
                  {mode.label}
                </span>
                <span id={`${id}-hint`} className="text-xs text-muted-foreground">
                  {mode.hint}
                </span>
                {mode.warning && (
                  <span id={`${id}-warning`} className="flex items-start gap-1.5 text-xs text-tone-warning-fg">
                    <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
                    {mode.warning}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </fieldset>
    </SettingsSection>
  );
}
