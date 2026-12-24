// Who on the staff directory "Email this call to a member" offers: nobody, staff at the organisation's own domains
// (the default), or everyone with an address; and whether they can be sent the transcript. Only settings.sharing shows
// this card; the API checks it too.
import { TriangleAlertIcon } from "lucide-react";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { useCan } from "@/lib/capabilities";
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
      <TranscriptsField form={form} />
    </SettingsSection>
  );
}

/**
 * Whether a call's transcript can be emailed to staff-directory people too. Off unless turned on. Only someone who can
 * read transcripts turns it on (the API checks too); anyone with this card can turn it off.
 */
function TranscriptsField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const can = useCan();
  const on = useWatch({ control: form.control, name: "staff_transcripts" }) ?? false;
  const mode = useWatch({ control: form.control, name: "staff_share_mode" });
  const staffOff = mode === "off";
  const mayTurnOn = can("calls.transcripts");
  const disabled = !on && (staffOff || !mayTurnOn);
  const note = !on
    ? staffOff
      ? "Turned off: calls can't be emailed to the staff directory."
      : !mayTurnOn
        ? "Only someone who can read transcripts can turn this on."
        : null
    : null;
  return (
    <Field orientation="horizontal" className="mt-4 items-start gap-3" data-disabled={disabled || undefined}>
      <Checkbox
        id="staff-transcripts"
        className="mt-0.5"
        checked={on}
        disabled={disabled}
        aria-describedby={describedBy("staff-transcripts-hint", on && "staff-transcripts-warning", note && "staff-transcripts-note")}
        onCheckedChange={(checked) => form.setValue("staff_transcripts", checked === true, { shouldDirty: true })}
      />
      <div className="grid gap-1">
        <FieldLabel htmlFor="staff-transcripts" className="cursor-pointer">
          Staff-directory people can be sent the transcript
        </FieldLabel>
        <FieldDescription id="staff-transcripts-hint">
          Lets “Email this call to a member” include the transcript for them too. They still get no link to the call.
        </FieldDescription>
        {on && (
          <span id="staff-transcripts-warning" className="flex items-start gap-1.5 text-xs text-tone-warning-fg">
            <TriangleAlertIcon className="mt-px size-3.5 shrink-0" aria-hidden="true" />
            Transcripts then leave Keevah by email, word for word, to people with no Keevah account.
          </span>
        )}
        {note && (
          <FieldDescription id="staff-transcripts-note">{note}</FieldDescription>
        )}
      </div>
    </Field>
  );
}
