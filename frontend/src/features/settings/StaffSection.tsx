import { BanIcon, MailIcon, MessageCircleQuestionMarkIcon, PlusIcon, Trash2Icon, TriangleAlertIcon } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { Controller, useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { ListToolbar } from "@/components/common/ListToolbar";
import { SortHeader } from "@/components/common/SortHeader";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useUser } from "@/auth/auth";
import { ImportMenu } from "@/features/imports/ImportDialog";
import { can } from "@/lib/capabilities";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { NativeSelect } from "@/components/ui/native-select";
import { useHeldOrder } from "@/hooks/use-held-order";
import { useListControls, type FilterDef } from "@/hooks/use-list-controls";
import { humanize } from "@/lib/format";
import type { SendNotes, Tenant } from "@/types/api";
import {
  departmentChoices,
  describedBy,
  isBlankStaffRow,
  MAX_STAFF,
  normaliseDepartmentName,
  SEND_NOTES_LABELS,
  staffEmailKey,
  staffKey,
  staffRow,
  staffWarnings,
  tidyName,
  type SettingsPath,
  type SettingsValues,
  type StaffRow,
} from "./settings-form";
import { ChoiceSegments, type Choice } from "./ChoiceSegments";
import { SettingsSection } from "./SettingsSection";
import { StaffPinButton } from "./StaffPinDialog";

// One line a person from 1024px: name, extension, department, email, Send notes, then the warning, PIN and remove
// buttons (three 2rem slots, kept even when empty so the columns line up). From 640px the email and Send notes wrap to
// a second line; on a phone the name shares the first line with the buttons, and the extension and department share
// the second.
const ACTIONS_WIDTH = "6.5rem";
const ROW_GRID =
  "grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_6.5rem] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_8rem_11rem_6.5rem] " +
  "lg:grid-cols-[minmax(0,1fr)_5.5rem_minmax(0,1.15fr)_minmax(0,1.4fr)_8rem_6.5rem]";
const SEND_NOTES_CHOICES: Array<Choice<SendNotes>> = [
  { value: "never", label: SEND_NOTES_LABELS.never, icon: BanIcon, hint: "Never: no call notes" },
  { value: "always", label: SEND_NOTES_LABELS.always, icon: MailIcon, hint: "Always: notes after every call put through to them or their department" },
  { value: "ask", label: SEND_NOTES_LABELS.ask, icon: MessageCircleQuestionMarkIcon, hint: "Ask them: a warm transfer asks whether they want the notes" },
];
const ASK_OFF_HINT = "Ask them isn't offered in a Cold department, where nobody is asked";
/** A column heading that doesn't sort, set like the ones that do. */
const PLAIN_HEAD = "self-center text-xs font-semibold tracking-[0.06em] text-muted-foreground uppercase";
/** Over each field on a phone, where the column labels don't fit; for screen readers only from 640px. */
const FIELD_LABEL = "mb-1.5 block text-xs font-medium text-muted-foreground sm:sr-only";
const LIMIT_ID = "staff-limit";
const UNSAVED = "Save or discard your changes first.";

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

/** A row as the list controls see it: its place in the form's list is how it's told apart, whatever the order shown. */
interface StaffItemData {
  row: StaffRow;
  index: number;
  pinSet: boolean;
  warned: boolean;
}
type StaffSortKey = "order" | "name" | "extension" | "department" | "email";
type StaffFilter = "department" | "pin" | "email" | "notes" | "warning";

const NO_DEPARTMENT = "-none";
const SORT_COLUMNS: Array<[StaffSortKey, string]> = [
  ["name", "Name"],
  ["extension", "Extension"],
  ["department", "Department"],
  ["email", "Email"],
];
const blank = (text: string) => text.trim() || null;
const SORTERS: Record<StaffSortKey, (item: StaffItemData) => string | number | null> = {
  order: (item) => item.index,
  name: (item) => blank(tidyName(item.row.name)),
  extension: (item) => blank(item.row.extension),
  department: (item) => blank(item.row.department),
  email: (item) => blank(item.row.email),
};
const SORT_LABELS: Partial<Record<StaffSortKey, string>> = {
  order: "Saved order",
  name: "Name",
  extension: "Extension",
  department: "Department",
  email: "Email",
};
const searchText = ({ row }: StaffItemData) =>
  [row.name, row.extension, row.department, humanize(row.department), row.email].join(" ");
const hasEmail = ({ row }: StaffItemData) => row.email.trim() !== "";
const INITIAL_SORT: { key: StaffSortKey; direction: "asc" | "desc" } = { key: "order", direction: "asc" };

function staffFilters(departments: string[]): Record<StaffFilter, FilterDef<StaffItemData>> {
  return {
    department: {
      label: "Department",
      options: [
        ...departments.map((name) => ({ value: name, label: humanize(name), test: ({ row }: StaffItemData) => row.department === name })),
        { value: NO_DEPARTMENT, label: "No department", test: ({ row }) => !row.department },
      ],
    },
    pin: {
      label: "Dial-out PIN",
      options: [
        { value: "set", label: "PIN set", test: (item) => item.pinSet },
        { value: "unset", label: "No PIN", test: (item) => !item.pinSet },
      ],
    },
    email: {
      label: "Email",
      options: [
        { value: "has", label: "Has an email", test: hasEmail },
        { value: "none", label: "No email", test: (item) => !hasEmail(item) },
      ],
    },
    notes: {
      label: "Call notes",
      options: SEND_NOTES_CHOICES.map(({ value }) => ({
        value,
        label: SEND_NOTES_LABELS[value],
        test: ({ row }: StaffItemData) => row.send_notes === value,
      })),
    },
    warning: {
      label: "Extension warnings",
      options: [{ value: "warned", label: "Has a warning", test: (item) => item.warned }],
    },
  };
}

/** The first input of a row that is marked wrong. */
const firstInvalid = (item: Element | null) => item?.querySelector<HTMLElement>('[aria-invalid="true"]') ?? null;

/** As for names: a duplicate address's error is on the later row, so editing one row can make or clear another's. */
function revalidateOtherEmails(form: UseFormReturn<SettingsValues>, except: number, key: string) {
  const paths = form.getValues("staff").flatMap((row, j): SettingsPath[] => {
    if (j === except) return [];
    const path: SettingsPath = `staff.${j}.email`;
    const clash = !!key && !isBlankStaffRow(row) && staffEmailKey(row.email) === key;
    return clash || form.getFieldState(path).error ? [path] : [];
  });
  if (paths.length) void form.trigger(paths);
}

export function StaffSection({
  form,
  tenant,
  dirty = false,
  onImported,
}: {
  form: UseFormReturn<SettingsValues>;
  tenant: Tenant;
  /** The settings form has unsaved changes, so an upload (which saves at once) would clash with them. */
  dirty?: boolean;
  /** Runs after an upload is applied: the form takes the saved list. */
  onImported?: () => void;
}) {
  const me = useUser();
  // Who can see and manage dial-out PINs, as the API tells staff_with_pin.
  const showPins = can(me, "dial_out.manage");
  const { control } = form;
  // A PIN belongs to a name on the saved list, so only a saved person can have one set.
  const savedNames = useMemo(() => new Set((tenant.staff_directory ?? []).map((p) => p.name)), [tenant.staff_directory]);
  const withPin = useMemo(() => new Set(tenant.staff_with_pin ?? []), [tenant.staff_with_pin]);
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "staff" });
  const rows = useWatch({ control, name: "staff" }) ?? [];
  // The departments as they're being edited, so a new one can be chosen before it's saved.
  const watchedDepartments = useWatch({ control, name: "departments" });
  const departments = departmentChoices(watchedDepartments ?? []);
  // Nobody is asked on a cold transfer, so Ask them isn't offered to people in these departments (#74).
  const coldDepartments = new Set(
    (watchedDepartments ?? []).filter((d) => d.transfer === "cold").map((d) => normaliseDepartmentName(d.name)),
  );
  const receptionist = (useWatch({ control, name: "receptionist_name" }) ?? "").trim() || "the receptionist";
  const extensionLength = useWatch({ control, name: "staff_extension_length" }) ?? "";
  const warnings = staffWarnings(rows, extensionLength);
  const warningsByRow = new Map<number, string[]>();
  for (const w of warnings) for (const i of w.rows) warningsByRow.set(i, [...(warningsByRow.get(i) ?? []), w.message]);
  const items: StaffItemData[] = rows.map((row, index) => ({
    row,
    index,
    pinSet: (() => { const p = pinState(row, savedNames, withPin); return p.kind === "saved" && p.hasPin; })(),
    warned: warningsByRow.has(index),
  }));
  // PINs are dial_out.manage only: without it the PIN filter is not offered.
  const filters = useMemo(() => {
    const all = staffFilters(departmentChoices(watchedDepartments ?? []));
    // Without the PIN filter the list controls just have three filters, not four: they go by the keys present.
    return (showPins ? all : { department: all.department, email: all.email, notes: all.notes, warning: all.warning }) as typeof all;
  }, [watchedDepartments, showPins]);
  const controls = useListControls({
    rows: items,
    searchText,
    sorters: SORTERS,
    initialSort: INITIAL_SORT,
    labels: SORT_LABELS,
    filters,
    storageKey: `ng:list:staff:${tenant.id}`,
  });
  const importMenu = (
    <ImportMenu
      tenantId={tenant.id}
      list="staff"
      canChange={can(me, "settings.staff")}
      disabledReason={dirty ? UNSAVED : undefined}
      onApplied={onImported}
      shown={controls.visible.map(({ row }) => ({
        Name: row.name.trim(),
        Extension: row.extension.trim(),
        Department: row.department,
        Email: row.email.trim(),
        "Send notes": row.send_notes,
      }))}
    />
  );
  const listRef = useRef<HTMLUListElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const afterRemove = useRef<number | null>(null);
  const atLimit = fields.length >= MAX_STAFF;
  const listError = errors.staff?.message ?? errors.staff?.root?.message;

  // Rows are shown in the order the controls give, but each keeps its place in the form's list, so what's typed in a
  // row is that person's, and the order saved is the order of the list, whatever is shown.
  // A row with a problem always shows, even when the find box or a filter would hide it.
  const errorRows = fields.flatMap((_, i) => (errors.staff?.[i] && Object.keys(errors.staff[i]).length ? [i] : []));
  const shown = new Set(controls.visibleIndexes);
  const forced = errorRows.filter((i) => !shown.has(i));
  // A row just added isn't in the watched values yet; it shows at once so it can take focus.
  const unwatched = fields.flatMap((_, i) => (i >= rows.length ? [i] : []));
  const base = [...controls.visibleIndexes, ...forced, ...unwatched].filter((i) => i < fields.length);
  // While focus is inside the list the whole order is held as it was, so a row you are editing, and the rows around
  // it, don't move because of what you typed. It takes effect again once focus leaves the list.
  const ids = useMemo(() => fields.map((field) => field.id), [fields]);
  const held = useHeldOrder(listRef, ids, base);
  const order = held.order;

  // A row that was hidden and now shows for its error: after a Save attempt (and only then), move focus to the field
  // that's wrong, as for any other row. Typing in the find box or fixing another row must never move focus.
  const { submitCount } = form.formState;
  const lastSubmit = useRef(submitCount);
  useEffect(() => {
    if (submitCount === lastSubmit.current) return;
    lastSubmit.current = submitCount;
    if (!forced.length) return;
    const li = listRef.current?.querySelector(`[data-staff-index="${forced[0]}"]`) ?? null;
    firstInvalid(li)?.focus();
  });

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
    // Focus goes by place on screen, which isn't the place in the list when it's sorted or filtered.
    afterRemove.current = Math.max(order.indexOf(index), 0);
    held.clear();
    remove(index);
  };

  // A new row would be hidden by a find or filter that doesn't match it, so those are cleared first.
  const addRow = () => {
    controls.clear();
    held.clear();
    append(staffRow(), { shouldFocus: true, focusName: `staff.${fields.length}.name` });
  };

  return (
    <SettingsSection
      id="staff"
      title="Staff directory"
      description="People callers can ask for by name."
      info={
        <div className="space-y-2">
          <p>
            Each person is put through the way their department is set up. For someone with no department,{" "}
            {receptionist} asks them first.
          </p>
          <p>
            Call notes go to people, at their email here. Always: after every call put through to them, or to their
            department. Ask them: {receptionist} asks when she puts the call through (only on a warm transfer). Never:
            no notes.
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
            <ListToolbar controls={controls} searchLabel="Find a person" noun="staff" actions={importMenu} />
            {/* The column labels sort. Each field has its own label too, which a screen reader reads. */}
            <div role="row" className="flex flex-wrap items-center gap-x-2 pt-1">
              <span className="text-xs text-muted-foreground">Sort by</span>
              <SortHeader inForm label="Saved order" sortKey="order" controls={controls} />
              {SORT_COLUMNS.map(([key, label]) => (
                <SortHeader key={key} inForm label={label} sortKey={key} controls={controls} className="lg:hidden" />
              ))}
            </div>
            <div role="row" className={cn(ROW_GRID, "hidden pt-1 lg:grid")}>
              {SORT_COLUMNS.map(([key, label]) => (
                <SortHeader key={key} inForm label={label} sortKey={key} controls={controls} />
              ))}
              <span aria-hidden="true" className={PLAIN_HEAD}>
                Send notes
              </span>
            </div>
            {order.length === 0 && (
              <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
                No one matches. Use Clear to see everyone.
              </p>
            )}
            <ul ref={listRef} className="divide-y" onFocus={held.onFocus} onBlur={held.onBlur}>
              {order.map((index) => {
                const field = fields[index]!;
                return (
                  <StaffItem
                    key={field.id}
                    form={form}
                    index={index}
                    id={`staff-${field.id}`}
                    row={rows[index]}
                    departments={departments}
                    coldDepartments={coldDepartments}
                    onRemove={() => removeRow(index)}
                    pin={pinState(rows[index], savedNames, withPin)}
                    showPin={showPins}
                    warning={(warningsByRow.get(index) ?? []).join(" ")}
                    tenantId={tenant.id}
                  />
                );
              })}
            </ul>
          </div>
        )}

        {warnings.length > 0 && <StaffWarnings messages={warnings.map((w) => w.message)} />}

        <FieldError>{listError}</FieldError>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {fields.length === 0 && importMenu}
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
export type PinState = { kind: "none" } | { kind: "unsaved" } | { kind: "saved"; name: string; hasPin: boolean };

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
  coldDepartments,
  onRemove,
  pin,
  showPin,
  warning,
  tenantId,
}: {
  form: UseFormReturn<SettingsValues>;
  index: number;
  /** Stable for the row's life, so ids survive a removal above it. */
  id: string;
  row: StaffRow | undefined;
  departments: string[];
  coldDepartments: Set<string>;
  onRemove: () => void;
  pin: PinState;
  showPin: boolean;
  /** What's wrong with their extension, in words; "" when nothing is. */
  warning: string;
  tenantId: number;
}) {
  const { control, register, setValue } = form;
  const rowErrors = form.formState.errors.staff?.[index];
  const nameError = rowErrors?.name?.message;
  const extensionError = rowErrors?.extension?.message;
  const departmentError = rowErrors?.department?.message;
  const emailError = rowErrors?.email?.message;
  const notesError = rowErrors?.send_notes?.message;
  const path = `staff.${index}` as const;
  const cold = !!row?.department && coldDepartments.has(row.department);
  const nameField = register(`${path}.name`);
  const label = row?.name?.trim() || `person ${index + 1}`;
  const emailField = register(`${path}.email`);
  // Without sight of PINs the person can't tell who has one, so a rename gets a heads-up.
  const was = form.formState.defaultValues?.staff?.[index]?.name;
  const renamed = pin.kind === "unsaved" && !!was && tidyName(was) !== tidyName(row?.name ?? "");

  return (
    <li data-staff-index={index} className="space-y-1 py-3 first:pt-0 last:pb-0">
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
                title={field.value ? humanize(field.value) : undefined}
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
        <div className="col-span-3 min-w-0 sm:col-span-2 lg:col-span-1">
          <label htmlFor={`${id}-email`} className={FIELD_LABEL}>
            Email
          </label>
          <Input
            id={`${id}-email`}
            title={row?.email || undefined}
            type="text"
            inputMode="email"
            dir="ltr"
            placeholder="maria@example.com"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={!!emailError}
            aria-describedby={describedBy(emailError && `${id}-email-error`)}
            {...emailField}
            onBlur={(event) => {
              revalidateOtherEmails(form, index, staffEmailKey(event.target.value));
              return emailField.onBlur(event);
            }}
          />
        </div>
        <div className="col-span-3 min-w-0 sm:col-span-2 lg:col-span-1">
          <span id={`${id}-for`} hidden>
            for {label}
          </span>
          <Controller
            control={control}
            name={`${path}.send_notes`}
            render={({ field }) => (
              <ChoiceSegments
                legend="Send notes"
                legendClassName={FIELD_LABEL}
                labelledBy={`${id}-for`}
                name={`${id}-send-notes`}
                compact="lg:sr-only"
                // A choice already saved stays, so it can be seen and changed; it's refused on Save.
                choices={SEND_NOTES_CHOICES.map((choice) =>
                  choice.value === "ask" && cold && field.value !== "ask"
                    ? { ...choice, disabled: true, hint: ASK_OFF_HINT }
                    : choice,
                )}
                value={field.value}
                inputRef={field.ref}
                invalid={!!notesError}
                describedBy={describedBy(notesError && `${id}-send-notes-error`)}
                onChange={(next) => {
                  field.onChange(next);
                  form.clearErrors(`${path}.send_notes`);
                  // Always and Ask need an email: say so on the email now, not only on Save.
                  if (form.getFieldState(`${path}.email`).error || next !== "never") {
                    void form.trigger(`${path}.email`);
                  }
                }}
              />
            )}
          />
        </div>
        <div
          className="col-start-3 row-start-1 flex items-center justify-end self-end sm:col-start-4 lg:col-start-6"
          style={{ width: ACTIONS_WIDTH }}
        >
          {/* A slot of the same width with or without a warning, so the columns line up. */}
          <span className="inline-flex size-8 items-center justify-center">
            {warning && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span
                    role="img"
                    aria-label={warning}
                    tabIndex={0}
                    className="relative inline-flex size-8 items-center justify-center rounded-md text-tone-warning-fg outline-none pointer-coarse:after:absolute pointer-coarse:after:-inset-2.5 focus-visible:ring-3 focus-visible:ring-ring/50"
                  >
                    <TriangleAlertIcon className="size-4" aria-hidden="true" />
                  </span>
                </TooltipTrigger>
                <TooltipContent>{warning}</TooltipContent>
              </Tooltip>
            )}
          </span>
          {showPin && <StaffPinButton tenantId={tenantId} pin={pin} id={id} />}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="text-muted-foreground hover:text-destructive"
            aria-label={`Remove ${label}`}
            data-remove-person=""
            onClick={onRemove}
          >
            <Trash2Icon aria-hidden="true" />
          </Button>
        </div>
      </div>
      <FieldError id={`${id}-name-error`}>{nameError}</FieldError>
      {!showPin && renamed && (
        <p className="text-xs text-muted-foreground">Renaming may remove this person's dial-out PIN, if they have one.</p>
      )}
      <FieldError id={`${id}-extension-error`}>{extensionError}</FieldError>
      <FieldError id={`${id}-department-error`}>{departmentError}</FieldError>
      <FieldError id={`${id}-email-error`}>{emailError}</FieldError>
      <FieldError id={`${id}-send-notes-error`}>{notesError}</FieldError>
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
