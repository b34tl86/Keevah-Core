import type { UseFormReturn } from "react-hook-form";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

type TimingField = "ring_seconds" | "max_call_minutes" | "silence_prompt_seconds" | "silence_hangup_seconds";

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
];

/** Timings that callers feel. They apply from the next call; the telephony service needs no restart. */
export function CallHandlingSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { errors } = form.formState;
  return (
    <SettingsSection
      id="call-handling"
      title="Call handling"
      description="How long things take on a call. Changes apply from the next call."
    >
      <div className="grid gap-x-8 gap-y-6 sm:grid-cols-2">
        {FIELDS.map(({ name, label, unit, help }) => {
          const id = `call-${name}`;
          const error = errors[name]?.message;
          return (
            <Field key={name} data-invalid={!!error}>
              <FieldLabel htmlFor={id}>{label}</FieldLabel>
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
              <FieldDescription id={`${id}-help`}>{help}</FieldDescription>
              <FieldError id={`${id}-error`}>{error}</FieldError>
            </Field>
          );
        })}
      </div>
    </SettingsSection>
  );
}
