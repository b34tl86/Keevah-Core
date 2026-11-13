// Staff recognition (issue #28): how the phone system shows a staff extension in the caller ID, and a tool to try a
// caller ID against the list as it is on the form. The match itself is the telephony service's (staff_calls.match),
// called through the API, so what this shows is what a call does.
import { useMutation } from "@tanstack/react-query";
import { useId, useState, type KeyboardEvent, type SyntheticEvent } from "react";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { tenantApi } from "@/features/tenants/api";
import { errorMessage } from "@/lib/errors";
import type { RecognitionTestResult, StaffMatchRule } from "@/types/api";
import {
  describedBy,
  EXTENSION_LENGTH_MAX,
  EXTENSION_LENGTH_MIN,
  parsePrefixes,
  staffList,
  type SettingsValues,
} from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { InfoTip } from "@/components/common/InfoTip";
import { FieldRow } from "@/components/common/FieldRow";

const RULES: Record<StaffMatchRule, string> = {
  extension: "the caller ID is their extension",
  prefix: "their extension, after a prefix",
  last_digits: "the caller ID's last digits",
  name: "the caller ID name",
};

/** The test tool's answer in plain words. */
function describeRecognition(result: RecognitionTestResult): string {
  const names = result.names;
  if (result.status === "recognised") return `Recognised as ${names[0]} (${RULES[result.rule ?? "extension"]}).`;
  if (result.status === "ambiguous") {
    return `Shared by ${names.slice(0, -1).join(", ")} and ${names.at(-1)}: the receptionist asks which of them is calling.`;
  }
  return "Not recognised: the receptionist answers as for an outside caller.";
}

export function StaffRecognitionSection({ form, tenantId }: { form: UseFormReturn<SettingsValues>; tenantId: number }) {
  const { errors } = form.formState;
  const lengthError = errors.staff_extension_length?.message;
  const prefixesError = errors.staff_strip_prefixes?.message;
  const byName = useWatch({ control: form.control, name: "staff_match_caller_name" }) ?? false;
  const lengthId = "staff-extension-length";
  const prefixesId = "staff-strip-prefixes";
  return (
    <SettingsSection
      id="staff-recognition"
      title="Staff recognition"
      info="Calling from their own extension, staff are greeted by first name. If your phone system sends the extension with something in front of it, or as a full number, tell Keevah here. The caller ID only decides the greeting: dialling out always needs the person's PIN."
    >
      <div className="grid gap-4">
        <FieldRow>
        <Field data-invalid={!!lengthError}>
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={lengthId}>
              Extension length <span className="font-normal text-muted-foreground">(optional)</span>
            </FieldLabel>
            <InfoTip label="Extension length" id={`${lengthId}-more`}>
              A longer caller ID is matched by its last digits, for a phone system that sends staff calls as a full
              number. An outside number ending in the same digits would then be greeted as that person too, so prefixes
              are the safer choice when they work.
            </InfoTip>
          </div>
          <Input
            id={lengthId}
            inputMode="numeric"
            autoComplete="off"
            placeholder="4"
            className="w-24 font-mono tabular-nums"
            aria-invalid={!!lengthError}
            aria-describedby={describedBy(`${lengthId}-help`, `${lengthId}-more`, lengthError && `${lengthId}-error`)}
            {...form.register("staff_extension_length")}
          />
          <FieldDescription id={`${lengthId}-help`}>
            From {EXTENSION_LENGTH_MIN} to {EXTENSION_LENGTH_MAX} digits. Leave it empty to match the extension only.
          </FieldDescription>
          <FieldError id={`${lengthId}-error`}>{lengthError}</FieldError>
        </Field>

        <Field data-invalid={!!prefixesError}>
          <FieldLabel htmlFor={prefixesId}>
            Prefixes to take off <span className="font-normal text-muted-foreground">(optional)</span>
          </FieldLabel>
          <Input
            id={prefixesId}
            inputMode="tel"
            autoComplete="off"
            placeholder="e.g. 9, +971 4 234"
            className="font-mono"
            aria-invalid={!!prefixesError}
            aria-describedby={describedBy(`${prefixesId}-help`, prefixesError && `${prefixesId}-error`)}
            {...form.register("staff_strip_prefixes")}
          />
          <FieldDescription id={`${prefixesId}-help`}>
            Digits your phone system may put before an extension, such as a ring group&apos;s code or your main number,
            with a comma between them. Spaces, dashes and + are ignored.
          </FieldDescription>
          <FieldError id={`${prefixesId}-error`}>{prefixesError}</FieldError>
        </Field>
        </FieldRow>

        <Field orientation="horizontal" className="items-start gap-3">
          <Checkbox
            id="staff-match-caller-name"
            className="mt-0.5"
            checked={byName}
            aria-describedby="staff-match-caller-name-description"
            onCheckedChange={(checked) => form.setValue("staff_match_caller_name", checked === true, { shouldDirty: true })}
          />
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="staff-match-caller-name" className="cursor-pointer">
              Recognise staff by the caller ID name
            </FieldLabel>
            <InfoTip label="Recognise staff by the caller ID name" id="staff-match-caller-name-description">
              When the number matches nobody, a caller ID name that is someone&apos;s full name on the list (as the phone
              system shows it) is enough.
            </InfoTip>
          </div>
        </Field>

        <RecognitionTest form={form} tenantId={tenantId} />
      </div>
    </SettingsSection>
  );
}

/** Enter a caller ID and see who it matches, with the list and settings as they are on the form now. */
function RecognitionTest({ form, tenantId }: { form: UseFormReturn<SettingsValues>; tenantId: number }) {
  const id = useId();
  const [callerId, setCallerId] = useState("");
  const [callerName, setCallerName] = useState("");
  const test = useMutation({
    mutationFn: () => {
      const values = form.getValues();
      const length = values.staff_extension_length.trim();
      return tenantApi.testRecognition(tenantId, {
        caller_id: callerId.trim(),
        caller_name: callerName.trim() || null,
        staff_directory: staffList(values.staff),
        staff_extension_length: /^\d{1,2}$/.test(length) && Number(length) >= EXTENSION_LENGTH_MIN && Number(length) <= EXTENSION_LENGTH_MAX
          ? Number(length)
          : null,
        staff_strip_prefixes: parsePrefixes(values.staff_strip_prefixes).filter((p) => /^[0-9]{1,15}$/.test(p)).slice(0, 10),
        staff_match_caller_name: values.staff_match_caller_name,
      });
    },
  });
  const onSubmit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (callerId.trim()) test.mutate();
  };
  const onEnter = (event: KeyboardEvent) => {
    if (event.key === "Enter") onSubmit(event);
  };
  const resultId = `${id}-result`;
  // Not a <form>: it sits inside the settings form, and Enter here must test, not save.
  return (
    <div role="group" aria-labelledby={`${id}-title`} className="grid gap-3 rounded-lg border p-3">
      <div className="grid gap-1">
        <p id={`${id}-title`} className="text-sm font-medium">
          Test recognition
        </p>
        <p className="text-sm text-muted-foreground">
          Enter a caller ID as your phone system shows it, such as 1023, +971 4 234 1023 or sip:1023@pbx, to see who
          it would be greeted as. It uses the list and settings above, saved or not.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
        <Field>
          <FieldLabel htmlFor="staff-recognition-test">Caller ID</FieldLabel>
          <Input
            id="staff-recognition-test"
            autoComplete="off"
            className="font-mono"
            maxLength={200}
            value={callerId}
            onChange={(event) => setCallerId(event.target.value)}
            onKeyDown={onEnter}
            aria-describedby={test.data || test.error ? resultId : undefined}
          />
        </Field>
        <Field>
          <FieldLabel htmlFor={`${id}-name`}>
            Caller ID name <span className="font-normal text-muted-foreground">(optional)</span>
          </FieldLabel>
          <Input
            id={`${id}-name`}
            autoComplete="off"
            maxLength={200}
            value={callerName}
            onChange={(event) => setCallerName(event.target.value)}
            onKeyDown={onEnter}
          />
        </Field>
        <Button type="button" variant="outline" disabled={!callerId.trim() || test.isPending} onClick={onSubmit}>
          {test.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Test
        </Button>
      </div>
      <p id={resultId} role="status" className="text-sm empty:hidden">
        {test.data && (
          <>
            <span className="font-medium">{describeRecognition(test.data)}</span>
            {test.data.digits && <span className="text-muted-foreground"> Read as {test.data.digits}.</span>}
          </>
        )}
        {test.error && <span className="text-destructive">{errorMessage(test.error)}</span>}
      </p>
    </div>
  );
}
