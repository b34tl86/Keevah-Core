import { useWatch, type UseFormReturn } from "react-hook-form";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { InfoTip } from "@/components/common/InfoTip";
import { DAYS, describedBy, timeZones, type Day, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

/** `canChangeZone`: the time zone is the receptionist's clock (settings.reception); without it, it's shown read-only. */
export function HoursSection({ form, canChangeZone = true }: { form: UseFormReturn<SettingsValues>; canChangeZone?: boolean }) {
  const { register } = form;
  const { errors } = form.formState;
  const enabled = useWatch({ control: form.control, name: "hours_enabled" });
  const savedZone = form.formState.defaultValues?.time_zone;

  return (
    <SettingsSection
      id="hours"
      title="Opening hours"
      description="When staff can take transferred calls."
      info="Outside these hours the receptionist takes a message and tells callers when you reopen."
    >
      <FieldGroup>
        <Field data-invalid={!!errors.time_zone} className="[&>*:not([data-slot=field-description])]:max-w-sm">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="time-zone">Time zone</FieldLabel>
            <InfoTip label="Time zone" id="time-zone-description">
              Opening hours use this time zone, and the receptionist is told the local time on every call.
            </InfoTip>
          </div>
          <NativeSelect
            id="time-zone"
            aria-invalid={!!errors.time_zone}
            aria-describedby={describedBy(
              "time-zone-description",
              !canChangeZone && "time-zone-locked",
              errors.time_zone && "time-zone-error",
            )}
            disabled={!canChangeZone}
            {...register("time_zone")}
          >
            {timeZones(savedZone).map((zone) => (
              <option key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </option>
            ))}
          </NativeSelect>
          {!canChangeZone && (
            <FieldDescription id="time-zone-locked">Only an owner or admin can change it.</FieldDescription>
          )}
          <FieldError id="time-zone-error">{errors.time_zone?.message}</FieldError>
        </Field>

        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id="hours-enabled"
            className="mt-0.5"
            checked={enabled}
            aria-describedby="hours-enabled-description"
            onCheckedChange={(checked) => form.setValue("hours_enabled", checked === true, { shouldDirty: true })}
          />
          <div className="grid gap-1">
            <FieldLabel htmlFor="hours-enabled" className="cursor-pointer">
              Set opening hours
            </FieldLabel>
            <FieldDescription id="hours-enabled-description">
              {enabled
                ? "Calls are transferred only during these hours."
                : "Always open: calls can be transferred at any time."}
            </FieldDescription>
          </div>
        </Field>

        {enabled && (
          <ul aria-label="Opening hours by day" className="grid gap-2">
            {DAYS.map(([day, label]) => (
              <DayRow key={day} form={form} day={day} label={label} />
            ))}
          </ul>
        )}
      </FieldGroup>
    </SettingsSection>
  );
}

function DayRow({ form, day, label }: { form: UseFormReturn<SettingsValues>; day: Day; label: string }) {
  const open = useWatch({ control: form.control, name: `hours.${day}.open` });
  const error = form.formState.errors.hours?.[day]?.to?.message;
  const errorId = `hours-${day}-error`;
  return (
    <li className="grid gap-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Checkbox
          aria-label={`Open on ${label}`}
          checked={open}
          onCheckedChange={(checked) =>
            form.setValue(`hours.${day}.open`, checked === true, { shouldDirty: true, shouldValidate: true })
          }
        />
        <span className="w-24 text-sm font-medium">{label}</span>
        {open ? (
          <>
            <Input
              type="time"
              aria-label={`${label} opens`}
              className="w-28 tabular-nums"
              aria-invalid={!!error}
              aria-describedby={error ? errorId : undefined}
              {...form.register(`hours.${day}.from`)}
            />
            <span aria-hidden="true" className="text-muted-foreground">
              –
            </span>
            <Input
              type="time"
              aria-label={`${label} closes`}
              className="w-28 tabular-nums"
              aria-invalid={!!error}
              aria-describedby={error ? errorId : undefined}
              {...form.register(`hours.${day}.to`)}
            />
          </>
        ) : (
          <span className="text-sm text-muted-foreground">Closed</span>
        )}
      </div>
      {error && (
        <p id={errorId} className="text-sm text-destructive">
          {error}
        </p>
      )}
    </li>
  );
}
