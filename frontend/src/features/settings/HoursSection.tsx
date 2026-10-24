import { useWatch, type UseFormReturn } from "react-hook-form";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { DAYS, describedBy, timeZones, type Day, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

// Same look as <Input>; a native select keeps the 400-odd time zones searchable by typing.
const SELECT_CLASSES =
  "h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none " +
  "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive md:text-sm dark:bg-input/30";

export function HoursSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { register } = form;
  const { errors } = form.formState;
  const enabled = useWatch({ control: form.control, name: "hours_enabled" });
  const savedZone = form.formState.defaultValues?.time_zone;

  return (
    <SettingsSection
      id="hours"
      title="Opening hours"
      description="When staff can take transferred calls. Outside these hours the receptionist takes a message and tells callers when you reopen."
    >
      <FieldGroup>
        <Field data-invalid={!!errors.time_zone} className="max-w-sm">
          <FieldLabel htmlFor="time-zone">Time zone</FieldLabel>
          <select
            id="time-zone"
            className={SELECT_CLASSES}
            aria-invalid={!!errors.time_zone}
            aria-describedby={describedBy("time-zone-description", errors.time_zone && "time-zone-error")}
            {...register("time_zone")}
          >
            {timeZones(savedZone).map((zone) => (
              <option key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </option>
            ))}
          </select>
          <FieldDescription id="time-zone-description">
            Opening hours use this time zone, and the receptionist is told the local time on every call.
          </FieldDescription>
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
