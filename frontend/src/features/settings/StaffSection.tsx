import { PlusIcon, Trash2Icon, TriangleAlertIcon } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { humanize } from "@/lib/format";
import type { Tenant } from "@/types/api";
import {
  departmentChoices,
  describedBy,
  isBlankStaffRow,
  MAX_STAFF,
  staffKey,
  staffRow,
  staffWarnings,
  tidyName,
  type SettingsPath,
  type SettingsValues,
  type StaffRow,
} from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { StaffPinControl } from "./StaffPinDialog";

// Name, extension, department and remove on one line from 640px. On a phone the name shares the first line with the
// remove button, and the extension and department share the second.
const ROW_GRID =
  "grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2rem] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_8rem_11rem_2rem]";
/** Over each field on a phone, where the column labels don't fit; for screen readers only from 640px. */
const FIELD_LABEL = "mb-1.5 block text-xs font-medium text-muted-foreground sm:sr-only";
const LIMIT_ID = "staff-limit";

/** As for departments: a duplicate name's error is on the later row, so editing one row can make or clear another's. */
function revalidateOtherNames(form: UseFormReturn<SettingsValues>, except: number | null, key?: string) {
  const paths = form.getValues("staff").flatMap((row, j): SettingsPath[] => {
    if (j === except) return [];
    const path: SettingsPath = `staff.${j}.name`;
    const clash = !!key && !isBlankStaffRow(row) && staffKey(row.name) === key;
    return clash || form.getFieldState(path).error ? [path] : [];
  });
  if (paths.length) void form.trigger(paths);
}

export function StaffSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const { control } = form;
  // A PIN belongs to a name on the saved list, so only a saved person can have one set.
  const savedNames = useMemo(() => new Set((tenant.staff_directory ?? []).map((p) => p.name)), [tenant.staff_directory]);
  const withPin = useMemo(() => new Set(tenant.staff_with_pin ?? []), [tenant.staff_with_pin]);
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "staff" });
  const rows = useWatch({ control, name: "staff" }) ?? [];
  // The departments as they're being edited, so a new one can be chosen before it's saved.
  const departments = departmentChoices(useWatch({ control, name: "departments" }) ?? []);
  const receptionist = (useWatch({ control, name: "receptionist_name" }) ?? "").trim() || "the receptionist";
  const extensionLength = useWatch({ control, name: "staff_extension_length" }) ?? "";
  const warnings = staffWarnings(rows, extensionLength);
  const listRef = useRef<HTMLUListElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const afterRemove = useRef<number | null>(null);
  const atLimit = fields.length >= MAX_STAFF;
  const listError = errors.staff?.message ?? errors.staff?.root?.message;

  // After a removal: re-check names, then move focus to the row that took its place (or the one above, or "Add
  // person"), as Departments does.
  useEffect(() => {
    const index = afterRemove.current;
    if (index === null) return;
    afterRemove.current = null;
    revalidateOtherNames(form, null);
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>("[data-remove-person]");
    const target = buttons?.length ? buttons[Math.min(index, buttons.length - 1)] : addRef.current;
    target?.focus();
  }, [fields, form]);

  const removeRow = (index: number) => {
    afterRemove.current = index;
    remove(index);
  };

  const addRow = () => append(staffRow(), { shouldFocus: true, focusName: `staff.${fields.length}.name` });

  return (
    <SettingsSection
      id="staff"
      title="Staff directory"
      description="People callers can ask for by name."
      info={
        <div className="space-y-2">
          <p>
            Each person is put through the way their department is set up. For someone with no department,{" "}
            {receptionist} asks them first and no notes are sent.
          </p>
          <p>
            Calling from their own extension, staff are greeted by name. A dial-out PIN lets them ask {receptionist} to
            ring an outside number, when that's turned on under Call handling.
          </p>
        </div>
      }
    >
      <div className="space-y-4">
        {fields.length === 0 ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            No staff yet. Add the people callers ask for by name, so {receptionist} can put them through.
          </p>
        ) : (
          <div className="space-y-2">
            <p className="max-w-prose text-sm text-muted-foreground">Renaming someone removes their PIN.</p>
            {/* Column labels from 640px; each field has its own label too, which a screen reader reads. */}
            <div aria-hidden="true" className={cn(ROW_GRID, "hidden pt-2 text-sm font-medium sm:grid")}>
              <span>Name</span>
              <span>Extension</span>
              <span>Department</span>
            </div>
            <ul ref={listRef} className="divide-y">
              {fields.map((field, index) => (
                <StaffItem
                  key={field.id}
                  form={form}
                  index={index}
                  id={`staff-${field.id}`}
                  row={rows[index]}
                  departments={departments}
                  onRemove={() => removeRow(index)}
                  pin={pinState(rows[index], savedNames, withPin)}
                  tenantId={tenant.id}
                />
              ))}
            </ul>
          </div>
        )}

        {warnings.length > 0 && <StaffWarnings messages={warnings.map((w) => w.message)} />}

        <FieldError>{listError}</FieldError>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button
            ref={addRef}
            type="button"
            variant="outline"
            disabled={atLimit}
            aria-describedby={describedBy(atLimit && LIMIT_ID)}
            onClick={addRow}
          >
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Add person
          </Button>
          {atLimit && (
            <p id={LIMIT_ID} className="text-sm text-muted-foreground">
              Up to {MAX_STAFF} people.
            </p>
          )}
        </div>
      </div>
    </SettingsSection>
  );
}

/** What a row can do about a PIN: nothing for a blank row, "save first" for a new or renamed person. */
type PinState = { kind: "none" } | { kind: "unsaved" } | { kind: "saved"; name: string; hasPin: boolean };

function pinState(row: StaffRow | undefined, savedNames: Set<string>, withPin: Set<string>): PinState {
  if (!row || isBlankStaffRow(row)) return { kind: "none" };
  const name = tidyName(row.name);
  if (!savedNames.has(name)) return name ? { kind: "unsaved" } : { kind: "none" };
  return { kind: "saved", name, hasPin: withPin.has(name) };
}

/** One person: their name, extension and department, a remove button, and their dial-out PIN. */
function StaffItem({
  form,
  index,
  id,
  row,
  departments,
  onRemove,
  pin,
  tenantId,
}: {
  form: UseFormReturn<SettingsValues>;
  index: number;
  /** Stable for the row's life, so ids survive a removal above it. */
  id: string;
  row: StaffRow | undefined;
  departments: string[];
  onRemove: () => void;
  pin: PinState;
  tenantId: number;
}) {
  const { control, register, setValue } = form;
  const rowErrors = form.formState.errors.staff?.[index];
  const nameError = rowErrors?.name?.message;
  const extensionError = rowErrors?.extension?.message;
  const departmentError = rowErrors?.department?.message;
  const path = `staff.${index}` as const;
  const nameField = register(`${path}.name`);
  const label = row?.name?.trim() || `person ${index + 1}`;

  return (
    <li className="space-y-1 py-3 first:pt-0 last:pb-0">
      <div className={ROW_GRID}>
        <div className="col-span-2 min-w-0 sm:col-span-1">
          <label htmlFor={`${id}-name`} className={FIELD_LABEL}>
            Name
          </label>
          <Input
            id={`${id}-name`}
            placeholder="e.g. Maria Lopez"
            // A name in Arabic or Hebrew reads right to left.
            dir="auto"
            autoComplete="off"
            autoCapitalize="words"
            spellCheck={false}
            aria-invalid={!!nameError}
            aria-describedby={describedBy(nameError && `${id}-name-error`)}
            {...nameField}
            onBlur={(event) => {
              const tidy = tidyName(event.target.value);
              if (tidy !== event.target.value) setValue(`${path}.name`, tidy, { shouldDirty: true });
              revalidateOtherNames(form, index, staffKey(tidy));
              return nameField.onBlur(event);
            }}
          />
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-extension`} className={FIELD_LABEL}>
            Extension
          </label>
          <Input
            id={`${id}-extension`}
            inputMode="numeric"
            placeholder="1023"
            autoComplete="off"
            className="font-mono"
            aria-invalid={!!extensionError}
            aria-describedby={describedBy(extensionError && `${id}-extension-error`)}
            {...register(`${path}.extension`)}
          />
        </div>
        <div className="col-span-2 min-w-0 sm:col-span-1">
          <label htmlFor={`${id}-department`} className={FIELD_LABEL}>
            Department
          </label>
          <Controller
            control={control}
            name={`${path}.department`}
            render={({ field }) => (
              // Controlled, so the choice shown follows the list as departments are added, renamed and removed.
              <NativeSelect
                id={`${id}-department`}
                ref={field.ref}
                name={field.name}
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                aria-invalid={!!departmentError}
                aria-describedby={describedBy(departmentError && `${id}-department-error`)}
              >
                <option value="">None</option>
                {departments.map((name) => (
                  <option key={name} value={name}>
                    {humanize(name)}
                  </option>
                ))}
                {/* A department not in the list just now (a rename not yet settled): still shown, never "None". */}
                {field.value && !departments.includes(field.value) && (
                  <option value={field.value}>{humanize(field.value)}</option>
                )}
              </NativeSelect>
            )}
          />
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="col-start-3 row-start-1 self-end text-muted-foreground hover:text-destructive sm:col-start-4"
          aria-label={`Remove ${label}`}
          data-remove-person=""
          onClick={onRemove}
        >
          <Trash2Icon aria-hidden="true" />
        </Button>
      </div>
      <FieldError id={`${id}-name-error`}>{nameError}</FieldError>
      <FieldError id={`${id}-extension-error`}>{extensionError}</FieldError>
      <FieldError id={`${id}-department-error`}>{departmentError}</FieldError>
      {pin.kind === "saved" && <StaffPinControl tenantId={tenantId} name={pin.name} hasPin={pin.hasPin} id={id} />}
      {pin.kind === "unsaved" && (
        <p className="text-sm text-muted-foreground">
          Dial-out PIN: <span className="font-medium">Save first</span>
        </p>
      )}
    </li>
  );
}

/** Extensions that keep someone from being recognised when they call in. They still save. */
function StaffWarnings({ messages }: { messages: string[] }) {
  return (
    <div
      id="staff-warnings"
      className="rounded-lg border border-tone-warning-fg/30 bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg"
    >
      <p className="flex items-center gap-2 font-medium">
        <TriangleAlertIcon className="size-4 shrink-0" aria-hidden="true" />
        Check these extensions
      </p>
      <ul className="mt-1 list-disc space-y-0.5 pl-10">
        {messages.map((message) => (
          <li key={message}>{message}</li>
        ))}
      </ul>
    </div>
  );
}
