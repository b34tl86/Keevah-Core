// Returning callers (issue #41): whether Keeva is told a returning caller's name and any message still waiting, how
// far back she looks in the call history, whether callers who give their name are saved as contacts, and the country
// code local numbers are read with.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { ErrorState, FormError } from "@/components/common/states";
import { InfoTip } from "@/components/common/InfoTip";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import type { CallerSettings } from "@/types/api";
import { callerSettingsQuery, contactApi, contactKeys } from "./api";

const LOOK_BACK = [7, 14, 30, 60, 90, 180, 365];
const lookBackLabel = (days: number) => (days === 365 ? "1 year" : `${days} days`);

const schema = z.object({
  recognise_callers: z.boolean(),
  recognise_landline_callers: z.boolean(),
  recognise_days: z.string(),
  save_caller_contacts: z.boolean(),
  country_code: z
    .string()
    .trim()
    .regex(/^\+?[1-9][0-9]{0,2}$/, "Enter a country code of 1 to 3 digits, like 971."),
});
type Values = z.infer<typeof schema>;

const toValues = (s: CallerSettings): Values => ({
  recognise_callers: s.recognise_callers,
  recognise_landline_callers: s.recognise_landline_callers ?? false,
  recognise_days: String(s.recognise_days),
  save_caller_contacts: s.save_caller_contacts,
  country_code: s.country_code,
});

export function CallerSettingsCard({ tenantId }: { tenantId: number }) {
  const settings = useQuery(callerSettingsQuery(tenantId));
  return (
    <Card id="returning-callers" role="region" aria-labelledby="returning-callers-heading" className="scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-1">
          <h2 id="returning-callers-heading">Returning callers</h2>
          <InfoTip label="Returning callers">
            Keeva can greet a returning caller by name and knows when a message they left is still waiting. Caller ID
            can be faked, so she checks before using a name and never shares call details because of it.
          </InfoTip>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {settings.isError ? (
          <ErrorState error={settings.error} title="Couldn't load these settings" onRetry={() => void settings.refetch()} />
        ) : settings.data ? (
          <CallerSettingsForm key={JSON.stringify(settings.data)} tenantId={tenantId} saved={settings.data} />
        ) : (
          <p role="status" className="text-sm text-muted-foreground">
            Loading…
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function CallerSettingsForm({ tenantId, saved }: { tenantId: number; saved: CallerSettings }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(saved) });
  const recognise = useWatch({ control: form.control, name: "recognise_callers" });
  const recogniseLandline = useWatch({ control: form.control, name: "recognise_landline_callers" });
  const saveContacts = useWatch({ control: form.control, name: "save_caller_contacts" });
  const codeError = form.formState.errors.country_code?.message;

  const mutation = useMutation({
    mutationFn: (values: Values) =>
      contactApi.saveCallerSettings(tenantId, {
        recognise_callers: values.recognise_callers,
        ...(values.recognise_landline_callers || saved.recognise_landline_callers !== undefined
          ? { recognise_landline_callers: values.recognise_landline_callers }
          : {}),
        recognise_days: Number(values.recognise_days),
        save_caller_contacts: values.save_caller_contacts,
        country_code: values.country_code.trim().replace(/^\+/, ""),
      }),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      toast.success("Returning caller settings saved");
      queryClient.setQueryData(contactKeys.callerSettings(tenantId), next);
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={(event) => void onSubmit(event)} noValidate className="grid gap-6">
      <FormError message={formError} />
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id={`${id}-recognise`}
          className="mt-0.5"
          checked={recognise}
          aria-describedby={`${id}-recognise-description`}
          onCheckedChange={(checked) => form.setValue("recognise_callers", checked === true, { shouldDirty: true })}
        />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor={`${id}-recognise`} className="cursor-pointer">
            Recognise returning callers
          </FieldLabel>
          <InfoTip label="Recognise returning callers" id={`${id}-recognise-description`}>
            Looks the number up in Contacts first, then in recent calls.
          </InfoTip>
        </div>
      </Field>
      {recognise && (
        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id={`${id}-recognise-landline`}
            className="mt-0.5"
            checked={recogniseLandline}
            aria-describedby={`${id}-recognise-landline-description`}
            onCheckedChange={(checked) => form.setValue("recognise_landline_callers", checked === true, { shouldDirty: true })}
          />
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={`${id}-recognise-landline`} className="cursor-pointer">
              Recognise callers on landlines by name
            </FieldLabel>
            <InfoTip label="Recognise callers on landlines by name" id={`${id}-recognise-landline-description`}>
              Off by default. Landlines are often shared switchboards, so Keeva asks who is calling unless this is on or
              the contact isn&apos;t marked as shared.
            </InfoTip>
          </div>
        </Field>
      )}
      {recognise && (
        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={`${id}-days`}>Look back in calls for</FieldLabel>
            <InfoTip label="Look back in calls for" id={`${id}-days-description`}>
              Contacts are recognised whenever they call, however long ago.
            </InfoTip>
          </div>
          <NativeSelect id={`${id}-days`} aria-describedby={`${id}-days-description`} {...form.register("recognise_days")}>
            {[...new Set([...LOOK_BACK, saved.recognise_days])]
              .sort((a, b) => a - b)
              .map((days) => (
                <option key={days} value={String(days)}>
                  {lookBackLabel(days)}
                </option>
              ))}
          </NativeSelect>
        </Field>
      )}
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id={`${id}-save`}
          className="mt-0.5"
          checked={saveContacts}
          aria-describedby={`${id}-save-description`}
          onCheckedChange={(checked) => form.setValue("save_caller_contacts", checked === true, { shouldDirty: true })}
        />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor={`${id}-save`} className="cursor-pointer">
            Save callers as contacts
          </FieldLabel>
          <InfoTip label="Save callers as contacts" id={`${id}-save-description`}>
            A caller who gives their name is saved here, marked From a call. A contact&apos;s name is never changed by
            a call: you choose whether to use a new one. Staff extensions and blocked numbers are never saved, and with
            data retention on, callers who haven&apos;t called within the period are removed.
          </InfoTip>
        </div>
      </Field>
      <Field data-invalid={!!codeError} className="sm:[&>*:not([data-slot=field-description])]:max-w-xs">
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor={`${id}-code`}>Country code for local numbers</FieldLabel>
          <InfoTip label="Country code for local numbers" id={`${id}-code-more`}>
            So 050 123 4567 and +971 50 123 4567 are the same caller.
          </InfoTip>
        </div>
        <Input
          id={`${id}-code`}
          inputMode="numeric"
          autoComplete="off"
          className="w-24 font-mono tabular-nums"
          aria-invalid={!!codeError}
          aria-describedby={[`${id}-code-description`, `${id}-code-more`, codeError && `${id}-code-error`]
            .filter(Boolean)
            .join(" ")}
          {...form.register("country_code")}
        />
        <FieldDescription id={`${id}-code-description`}>971 is the UAE.</FieldDescription>
        <FieldError id={`${id}-code-error`}>{codeError}</FieldError>
      </Field>
      <div>
        <Button type="submit" disabled={mutation.isPending || !form.formState.isDirty}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}
