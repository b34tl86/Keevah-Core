import { useWatch, type UseFormReturn } from "react-hook-form";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { can } from "@/lib/capabilities";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { InfoTip } from "@/components/common/InfoTip";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { useSettingsHref } from "./use-settings-href";

type TimingField =
  | "ring_seconds"
  | "max_call_minutes"
  | "silence_prompt_seconds"
  | "silence_hangup_seconds"
  | "wait_amber_seconds"
  | "wait_red_seconds";

const FIELDS: Array<{ name: TimingField; label: string; unit: string; help: string }> = [
  {
    name: "ring_seconds",
    label: "Ring a person for",
    unit: "seconds",
    help: "On a transfer, how long a staff member's phone rings before the receptionist takes a message instead.",
  },
  {
    name: "max_call_minutes",
    label: "Longest call",
    unit: "minutes",
    help: "A call that reaches this length is ended, so a line can't stay open forever.",
  },
  {
    name: "silence_prompt_seconds",
    label: "Check on a silent caller after",
    unit: "seconds",
    help: "The receptionist asks whether the caller is still there.",
  },
  {
    name: "silence_hangup_seconds",
    label: "Then hang up after",
    unit: "more seconds",
    help: "If the caller stays silent after being asked, the receptionist says goodbye.",
  },
  {
    name: "wait_amber_seconds",
    label: "Waiting caller turns amber after",
    unit: "seconds",
    help: "On the Reception page, a caller waiting for a person to answer turns amber after this long.",
  },
  {
    name: "wait_red_seconds",
    label: "Then red after",
    unit: "seconds",
    help: "And red after this long, so the receptionist sees who has waited longest. It has to be longer than the amber time.",
  },
];

/** Timings that callers feel. They apply from the next call; the telephony service needs no restart. */
export function CallHandlingSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { errors } = form.formState;
  return (
    <SettingsSection
      id="call-handling"
      title="Call timing"
      description="How long things take on a call. Changes apply from the next call."
    >
      <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
        {FIELDS.map(({ name, label, unit, help }) => {
          const id = `call-${name}`;
          const error = errors[name]?.message;
          return (
            <Field key={name} data-invalid={!!error}>
              <div className="flex items-center gap-1">
                <FieldLabel htmlFor={id}>{label}</FieldLabel>
                <InfoTip label={label} id={`${id}-help`}>
                  {help}
                </InfoTip>
              </div>
              <div className="flex items-center gap-2">
                <Input
                  id={id}
                  inputMode="numeric"
                  className="w-24 tabular-nums"
                  aria-invalid={!!error}
                  aria-describedby={describedBy(`${id}-help`, error && `${id}-error`)}
                  {...form.register(name)}
                />
                <span className="text-sm text-muted-foreground">{unit}</span>
              </div>
              <FieldError id={`${id}-error`}>{error}</FieldError>
            </Field>
          );
        })}
      </div>
    </SettingsSection>
  );
}

/**
 * Staff calling from their own extension can ask the receptionist to ring an outside number, once they key in their
 * PIN (set in the Staff directory). Off by default: it lets calls go out at the organisation's cost.
 */
export function DialOutSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "dial_out_enabled" }) ?? false;
  const error = form.formState.errors.outside_line_prefix?.message;
  const prefixId = "call-outside_line_prefix";
  const staff = useSettingsHref("/settings/staff");
  const contacts = useSettingsHref("/settings/contacts");
  // Dialling out and Contacts are separate permissions: link only to what this person may open.
  const canOpenContacts = can(useUser(), "contacts.view");
  return (
    <SettingsSection
      id="dial-out"
      title="Dialling out"
      description={
        <>
          Calls go out at the organisation&apos;s cost, so this is off until you turn it on. Each person needs a PIN,
          set in the <Link to={staff}>Staff directory</Link>.
        </>
      }
      info={
        <>
          Numbers they dial are saved to {canOpenContacts ? <Link to={contacts}>Contacts</Link> : "Contacts"}.
        </>
      }
    >
    <div className="grid gap-6">
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id="dial-out-enabled"
          className="mt-0.5"
          checked={on}
          aria-describedby="dial-out-enabled-description"
          onCheckedChange={(checked) => form.setValue("dial_out_enabled", checked === true, { shouldDirty: true })}
        />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="dial-out-enabled" className="cursor-pointer">
            Staff can dial outside numbers through Keevah
          </FieldLabel>
          <InfoTip label="Staff can dial outside numbers through Keevah" id="dial-out-enabled-description">
            Someone on the staff list, calling from their own extension, can ask for a UAE mobile or landline and is put
            through after keying in their dial-out PIN.
          </InfoTip>
        </div>
      </Field>
      {on && (
        <Field data-invalid={!!error} className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
          <FieldLabel htmlFor={prefixId}>
            Outside line prefix <span className="font-normal text-muted-foreground">(optional)</span>
          </FieldLabel>
          <Input
            id={prefixId}
            inputMode="numeric"
            autoComplete="off"
            className="w-24 font-mono tabular-nums"
            aria-invalid={!!error}
            aria-describedby={describedBy(`${prefixId}-help`, error && `${prefixId}-error`)}
            {...form.register("outside_line_prefix")}
          />
          <FieldDescription id={`${prefixId}-help`}>
            Digits your phone system needs before an outside number, such as 9. Leave it empty if it needs none.
          </FieldDescription>
          <FieldError id={`${prefixId}-error`}>{error}</FieldError>
        </Field>
      )}
    </div>
    </SettingsSection>
  );
}
