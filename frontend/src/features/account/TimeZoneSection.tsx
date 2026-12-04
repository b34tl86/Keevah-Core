// "Time zone": a super admin's own zone for views across every organisation. Inside one organisation, times follow
// that organisation's zone, as for its members. Operators only.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ME_KEY, useUser } from "@/auth/auth";
import { Section } from "@/components/common/Section";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { timeZones } from "@/features/settings/settings-form";
import { errorMessage } from "@/lib/errors";
import { accountApi } from "./api";

const SELECT_ID = "profile-time-zone";

export function TimeZoneSection() {
  const me = useUser();
  const queryClient = useQueryClient();
  const saved = me.own_time_zone ?? "UTC";
  const [value, setValue] = useState(saved);
  const [error, setError] = useState<string | null>(null);
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const save = useMutation({
    mutationFn: (zone: string) => accountApi.updateTimeZone(zone),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(ME_KEY, updated);
      setValue(updated.own_time_zone ?? "UTC");
      toast.success("Time zone saved.");
    },
    onError: (e) => setError(errorMessage(e)),
  });
  if (!me.is_super_admin) return null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    save.mutate(value);
  };
  return (
    <Section
      id="time-zone"
      title="Time zone"
      info="The time zone you read times and dates in when you look across every organisation. Inside one organisation, times follow that organisation's own zone."
    >
      <form onSubmit={submit} noValidate>
        <Field data-invalid={!!error} className="[&>*:not([data-slot=field-description])]:max-w-sm">
          <FieldLabel htmlFor={SELECT_ID}>My time zone</FieldLabel>
          <NativeSelect
            id={SELECT_ID}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-invalid={!!error}
            aria-describedby={`${SELECT_ID}-hint${error ? ` ${SELECT_ID}-error` : ""}`}
          >
            {timeZones(saved).map((zone) => (
              <option key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </option>
            ))}
          </NativeSelect>
          <FieldDescription id={`${SELECT_ID}-hint`}>Until you choose one, times show in UTC.</FieldDescription>
          <FieldError id={`${SELECT_ID}-error`}>{error}</FieldError>
        </Field>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button type="submit" variant="outline" disabled={value === saved || save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Save
          </Button>
          {browserZone && browserZone !== value && (
            <Button type="button" variant="ghost" onClick={() => setValue(browserZone)}>
              {`Use ${browserZone.replaceAll("_", " ")}`}
            </Button>
          )}
        </div>
      </form>
    </Section>
  );
}
