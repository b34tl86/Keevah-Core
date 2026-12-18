import { PlusIcon, Trash2Icon } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import { Controller, useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { useConfirm } from "@/components/common/confirm";
import { ListToolbar } from "@/components/common/ListToolbar";
import { SortHeader } from "@/components/common/SortHeader";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { ImportMenu } from "@/features/imports/ImportDialog";
import { Input } from "@/components/ui/input";
import { useUser } from "@/auth/auth";
import { can } from "@/lib/capabilities";
import { useHeldOrder } from "@/hooks/use-held-order";
import { useListControls, type FilterDef } from "@/hooks/use-list-controls";
import { pluralize } from "@/lib/format";
import type { DepartmentOptions } from "@/types/api";
import {
  clearDepartment,
  departmentRow,
  describedBy,
  followDepartmentRename,
  isBlankRow,
  isBlankStaffRow,
  MAX_DEPARTMENTS,
  normaliseDepartmentName,
  type DepartmentRow,
  type SettingsPath,
  type SettingsValues,
  type StaffRow,
} from "./settings-form";
import { SettingsSection } from "./SettingsSection";

const ROW_GRID = "grid grid-cols-[minmax(0,1fr)_minmax(0,7rem)_2rem] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_10rem_2rem]";
// From 50rem of list width each department is one line: its two stacked parts join one grid, headed once.
// The header uses it with "!" so it wins over ROW_GRID's own columns at that width.
const WIDE_COLUMNS = "@min-[50rem]/depts:grid-cols-[minmax(0,0.8fr)_5.5rem_8rem_7.5rem_minmax(0,1.2fr)_17rem_2rem]!";
const UNSAVED = "Save or discard your changes first.";
const HELP_ID = "dept-transfer-help";
const helpFor = (receptionist: string) =>
  `Cold puts the caller straight through. Warm: ${receptionist} asks your colleague first. Use Cold for ring groups, queues or menus.`;

type Transfer = DepartmentOptions["transfer"];
type SendNotes = DepartmentOptions["send_notes"];
type Ring = NonNullable<DepartmentOptions["ring"]>;
const RINGS: Array<Choice<Ring>> = [
  { value: "department", label: "Department" },
  { value: "fallback", label: "Fallback" },
];
const TRANSFERS: Array<Choice<Transfer>> = [
  { value: "cold", label: "Cold" },
  { value: "warm", label: "Warm" },
];
const SEND_NOTES: Array<Choice<SendNotes>> = [
  { value: "always", label: "Always" },
  { value: "ask", label: "Ask the colleague" },
  { value: "never", label: "Never" },
];
const NO_ROWS: DepartmentRow[] = [];
type ListRow = DepartmentRow & { openedAs: string; index: number };
type DepartmentSort = "order" | "name" | "extension" | "transfer";
type DepartmentFilter = "transfer" | "notes_email" | "waiting_audio";
const SORT_LABELS: Record<DepartmentSort, string> = { order: "Saved order", name: "Department name", extension: "Extension", transfer: "Transfer" };
// A department with no name (or extension) yet has nothing to rank, so it goes last.
const SORTERS: Record<DepartmentSort, (row: ListRow) => string | number | null> = {
  order: (row) => row.index,
  name: (row) => normaliseDepartmentName(row.name) || null,
  extension: (row) => row.extension.trim() || null,
  transfer: (row) => row.transfer,
};
const INITIAL_SORT: { key: DepartmentSort; direction: "asc" | "desc" } = { key: "order", direction: "asc" };
const searchText = (row: DepartmentRow) => `${row.name} ${row.extension} ${row.notes_email}`;
/** A small label over a row's option. */
const OPTION_LABEL = "mb-1.5 block text-xs font-medium text-muted-foreground @min-[50rem]/depts:sr-only";

/**
 * Duplicate-name errors live on the later row, so editing or removing one row can create or clear
 * an error on another. Re-check the other rows that already show a name error, or that now share
 * `name`.
 */
function revalidateOtherNames(form: UseFormReturn<SettingsValues>, except: number | null, name?: string) {
  const paths = form.getValues("departments").flatMap((row, j): SettingsPath[] => {
    if (j === except) return [];
    const path: SettingsPath = `departments.${j}.name`;
    const clash = !!name && !isBlankRow(row) && normaliseDepartmentName(row.name) === name;
    return clash || form.getFieldState(path).error ? [path] : [];
  });
  if (paths.length) void form.trigger(paths);
}

/** Apply `change` to the Staff list, a field at a time, so its rows aren't rebuilt. */
function changeStaff(form: UseFormReturn<SettingsValues>, change: (rows: StaffRow[]) => StaffRow[]) {
  const before = form.getValues("staff");
  change(before).forEach((row, i) => {
    if (row === before[i]) return;
    const path = `staff.${i}.department` as const;
    form.setValue(path, row.department, { shouldDirty: true });
    // An error from the server about the old department no longer applies.
    form.clearErrors(path);
  });
}

export function DepartmentsSection({
  form,
  tenantId,
  savedNames,
  dirty = false,
  onImported,
}: {
  form: UseFormReturn<SettingsValues>;
  tenantId: number;
  /** Department names currently saved on the server. Removing one of these asks first. */
  savedNames: ReadonlySet<string>;
  /** The settings form has unsaved changes, so an upload (which saves at once) would clash with them. */
  dirty?: boolean;
  /** Runs after an upload is applied: the form takes the saved list. */
  onImported?: () => void;
}) {
  const me = useUser();
  const { control, getValues } = form;
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "departments" });
  const rows = useWatch({ control, name: "departments" }) ?? NO_ROWS;
  const ownAudio = useWatch({ control, name: "waiting_departments" });
  // What is typed in the Receptionist name field, so the line follows it before the form is saved.
  const receptionist = (useWatch({ control, name: "receptionist_name" }) ?? "").trim() || "the receptionist";
  const help = helpFor(receptionist);
  const confirm = useConfirm();
  const listRef = useRef<HTMLUListElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const afterRemove = useRef<number | null>(null);
  // Each row's name as Staff knows it, by row id, from when the row is first focused. People follow a rename once the
  // new name is settled (on leaving the field, or on Enter), and never into a blank name or one another row has: from
  // there, a second rename would take that row's people too.
  const staffKnowsAs = useRef(new Map<string, string>());
  const atLimit = fields.length >= MAX_DEPARTMENTS;
  const listError = errors.departments?.message ?? errors.departments?.root?.message;

  // Each row's name as it was when the row first showed (its saved name; "" for a new row). The waiting audio is kept
  // under that name, so a rename in progress doesn't change which rows have their own audio.
  const [opened, setOpened] = useState<Record<string, string>>({});
  const fresh = fields.flatMap((field, i) => (field.id in opened ? [] : [[field.id, rows[i]?.name ?? ""] as const]));
  if (fresh.length) setOpened({ ...Object.fromEntries(fresh), ...opened });
  const listRows = useMemo<ListRow[]>(
    () =>
      rows.map((row, i) => ({
        ...row,
        index: i,
        openedAs: normaliseDepartmentName(opened[fields[i]?.id ?? ""] ?? row.name),
      })),
    [rows, fields, opened],
  );

  const filters = useMemo<Record<DepartmentFilter, FilterDef<ListRow>>>(() => {
    const hasOwnAudio = (row: ListRow) => !!row.openedAs && !!ownAudio?.[row.openedAs]?.audio;
    return {
      transfer: {
        label: "Transfer",
        options: [
          { value: "cold", label: "Cold", test: (row) => row.transfer === "cold" },
          { value: "warm", label: "Warm", test: (row) => row.transfer === "warm" },
        ],
      },
      notes_email: {
        label: "Notes email",
        options: [
          { value: "has", label: "Has a notes email", test: (row) => !!row.notes_email.trim() },
          { value: "none", label: "No notes email", test: (row) => !row.notes_email.trim() },
        ],
      },
      waiting_audio: {
        label: "Waiting audio",
        options: [
          { value: "own", label: "Has its own waiting audio", test: hasOwnAudio },
          { value: "organisation", label: "Uses the organisation's", test: (row) => !hasOwnAudio(row) },
        ],
      },
    };
  }, [ownAudio]);
  const controls = useListControls({
    rows: listRows,
    searchText,
    sorters: SORTERS,
    initialSort: INITIAL_SORT,
    labels: SORT_LABELS,
    filters,
    storageKey: `ng:list:departments:${tenantId}`,
  });

  // Which rows show, and in what order. The form's own array is never reordered: this only picks and orders the rows
  // drawn. A row with an error always shows. While focus is inside the list the order is held as it was, so a row you
  // are editing doesn't jump or vanish because of what you typed.
  const live = useMemo(() => {
    // The watched values can be a render behind the field array (a row just added, a form just reset): only draw
    // rows the array has, and always draw one the controls haven't seen yet.
    const indexes = controls.visibleIndexes.filter((i) => i < fields.length);
    fields.forEach((_, i) => {
      if ((errors.departments?.[i] || !rows[i]) && !indexes.includes(i)) indexes.push(i);
    });
    return indexes;
  }, [controls.visibleIndexes, fields, rows, errors.departments]);
  const ids = useMemo(() => fields.map((field) => field.id), [fields]);
  const held = useHeldOrder(listRef, ids, live);
  const shown = held.order;

  // After a removal: re-check names, then move focus to the row that took its place (or the
  // one above, or "Add department"), so keyboard users aren't dropped at the top of the page.
  useEffect(() => {
    const index = afterRemove.current;
    if (index === null) return;
    afterRemove.current = null;
    revalidateOtherNames(form, null);
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>("[data-remove-department]");
    const target = buttons?.length ? buttons[Math.min(index, buttons.length - 1)] : addRef.current;
    target?.focus();
  }, [fields, form]);

  const noteName = (id: string, value: string) => {
    if (!staffKnowsAs.current.has(id)) staffKnowsAs.current.set(id, normaliseDepartmentName(value));
  };

  const settleName = (id: string, index: number, value: string) => {
    const to = normaliseDepartmentName(value);
    const from = staffKnowsAs.current.get(id);
    if (!to || to === from) return;
    const taken = getValues("departments").some(
      (row, j) => j !== index && !isBlankRow(row) && normaliseDepartmentName(row.name) === to,
    );
    if (taken) return;
    staffKnowsAs.current.set(id, to);
    if (from) changeStaff(form, (staff) => followDepartmentRename(staff, from, to));
  };

  const removeRow = async (index: number) => {
    const name = normaliseDepartmentName(getValues(`departments.${index}.name`) ?? "");
    const id = fields[index]?.id ?? "";
    const known = staffKnowsAs.current.get(id) ?? name;
    const people = known
      ? getValues("staff").filter((row) => !isBlankStaffRow(row) && row.department === known).length
      : 0;
    const saved = !!name && savedNames.has(name);
    if (saved || people) {
      const consequences = [
        saved ? `Callers asking for ${name} will go to the fallback extension.` : "",
        people ? `${pluralize(people, "person", "people")} in ${known} will have no department.` : "",
      ];
      const ok = await confirm({
        title: `Remove ${name || known}?`,
        description: consequences.filter(Boolean).join(" "),
        confirmLabel: "Remove",
        destructive: true,
      });
      if (!ok) return;
    }
    if (known) changeStaff(form, (staff) => clearDepartment(staff, known));
    staffKnowsAs.current.delete(id);
    afterRemove.current = Math.max(0, shown.indexOf(index));
    remove(index);
  };

  const addRow = () => {
    // The new row would be filtered out or sorted away: show everything first.
    controls.clear();
    held.clear();
    append(departmentRow(), { shouldFocus: true, focusName: `departments.${fields.length}.name` });
  };

  const canChange = can(me, "settings.departments");
  const importMenu = (
    <ImportMenu
      tenantId={tenantId}
      list="departments"
      canChange={canChange}
      disabledReason={dirty ? UNSAVED : undefined}
      onApplied={onImported}
      shown={controls.visible.map((r) => ({
        Name: normaliseDepartmentName(r.name),
        Extension: r.extension.trim(),
        Transfer: r.transfer,
        "Notes email": r.notes_email.trim(),
      }))}
    />
  );

  return (
    <SettingsSection
      id="departments"
      title="Departments"
      description="Teams the receptionist can put callers through to, and how."
      info={
        <div className="space-y-2">
          <p>{help}</p>
          <p>
            Names are saved in lowercase with underscores: “Sales Team” becomes{" "}
            <span className="font-mono">sales_team</span>.
          </p>
        </div>
      }
    >
      <div className="space-y-4">
        {fields.length === 0 ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            No departments yet. Callers who ask for a team go to the fallback extension.
          </p>
        ) : (
          <div className="@container/depts space-y-2">
            <ListToolbar controls={controls} searchLabel="Find a department" noun="departments" actions={importMenu} />
            <div className="flex items-center gap-x-2 pt-1 text-xs text-muted-foreground">
              Sort by
              <SortHeader inForm label="Saved order" sortKey="order" controls={controls} />
            </div>
            {/* Behind the card's "?" for the eye; still each Transfer choice's description for a screen reader. */}
            <span id={HELP_ID} hidden>
              {help}
            </span>
            {/* Column labels: one grid, two columns on a phone and all five from 50rem of list width. Name, Extension
                and Transfer sort; the rest label inputs that carry the same name as their aria-label. */}
            <div className={`${ROW_GRID} pt-2 text-sm font-medium ${WIDE_COLUMNS}`}>
              <SortHeader inForm label="Department name" sortKey="name" controls={controls} />
              <SortHeader inForm label="Extension" sortKey="extension" controls={controls} />
              <span aria-hidden="true" data-column-head="" className="hidden self-center @min-[50rem]/depts:block">
                Rings
              </span>
              <SortHeader inForm label="Transfer" sortKey="transfer" controls={controls} className="hidden @min-[50rem]/depts:block" />
              {["Notes email", "Send notes"].map((head) => (
                <span key={head} aria-hidden="true" data-column-head="" className="hidden self-center @min-[50rem]/depts:block">
                  {head}
                </span>
              ))}
            </div>
            {shown.length === 0 && (
              <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
                No department matches. Clear the find box or the filters to see them all.
              </p>
            )}
            <ul ref={listRef} className="divide-y" onFocus={held.onFocus} onBlur={held.onBlur}>
              {shown.map((index) => {
                const field = fields[index]!;
                return (
                  <DepartmentItem
                    key={field.id}
                    form={form}
                    index={index}
                    id={`dept-${field.id}`}
                    row={rows[index]}
                    onNameFocus={(value) => noteName(field.id, value)}
                    onNameSettle={(value) => settleName(field.id, index, value)}
                    onRemove={() => void removeRow(index)}
                  />
                );
              })}
            </ul>
          </div>
        )}

        <FieldError>{listError}</FieldError>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {fields.length === 0 && importMenu}
          <Button
            ref={addRef}
            type="button"
            variant="outline"
            disabled={atLimit}
            aria-describedby={describedBy(atLimit && "dept-limit")}
            onClick={addRow}
          >
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            Add department
          </Button>
          {atLimit && (
            <p id="dept-limit" className="text-sm text-muted-foreground">
              You've reached the limit of {MAX_DEPARTMENTS} departments.
            </p>
          )}
        </div>
      </div>
    </SettingsSection>
  );
}

/** One department: its name, extension and remove button, then how it takes a transfer. */
function DepartmentItem({
  form,
  index,
  id,
  row,
  onNameFocus,
  onNameSettle,
  onRemove,
}: {
  form: UseFormReturn<SettingsValues>;
  index: number;
  /** Stable for the row's life, so ids and radio names survive a removal above it. */
  id: string;
  row: DepartmentRow | undefined;
  onNameFocus: (value: string) => void;
  /** The name is done with (the field is left, or Enter saves the form): the department's people follow it. */
  onNameSettle: (value: string) => void;
  onRemove: () => void;
}) {
  const { control, register, setValue, getValues, clearErrors } = form;
  const rowErrors = form.formState.errors.departments?.[index];
  const nameError = rowErrors?.name?.message;
  const extensionError = rowErrors?.extension?.message;
  const transferError = rowErrors?.transfer?.message;
  const ringError = rowErrors?.ring?.message;
  const emailError = rowErrors?.notes_email?.message;
  const sendError = rowErrors?.send_notes?.message;
  const path = `departments.${index}` as const;
  const nameField = register(`${path}.name`);
  const emailField = register(`${path}.notes_email`);
  const label = row?.name?.trim() || `department ${index + 1}`;
  // Every row has a Transfer, a Notes email and a Send notes: each one's name ends with its department ("Transfer for
  // billing"), read from this hidden text, so a screen reader can tell the rows apart. The visible labels stay short.
  const rowLabelId = `${id}-for`;
  const hasEmail = !!row?.notes_email?.trim();
  const cold = row?.transfer === "cold";
  // Send notes as it was when the email was cleared, so retyping the email brings that choice back.
  const sendBeforeClear = useRef<SendNotes | null>(null);

  return (
    <li
      className={cn(
        "group/dept relative space-y-1 py-4 first:pt-0 last:pb-0",
        "@min-[50rem]/depts:grid @min-[50rem]/depts:grid-cols-[minmax(0,0.8fr)_5.5rem_8rem_7.5rem_minmax(0,1.2fr)_17rem_2rem] @min-[50rem]/depts:items-start @min-[50rem]/depts:gap-x-2 @min-[50rem]/depts:gap-y-1 @min-[50rem]/depts:space-y-0 @min-[50rem]/depts:py-2.5",
      )}
    >
      <span id={rowLabelId} hidden>
        for {label}
      </span>
      <div className={`${ROW_GRID} @min-[50rem]/depts:contents`}>
        <Input
          id={`${id}-name`}
          title={row?.name || undefined}
          aria-label="Department name"
          placeholder="e.g. billing"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!nameError}
          aria-describedby={describedBy(nameError && `${id}-name-error`)}
          {...nameField}
          onFocus={(event) => onNameFocus(event.target.value)}
          // Enter saves the form without leaving the field, so the people follow here too, before the save.
          onKeyDown={(event) => {
            if (event.key === "Enter") onNameSettle(event.currentTarget.value);
          }}
          onBlur={(event) => {
            const normalised = normaliseDepartmentName(event.target.value);
            if (normalised !== event.target.value) setValue(`${path}.name`, normalised, { shouldDirty: true });
            revalidateOtherNames(form, index, normalised);
            onNameSettle(normalised);
            return nameField.onBlur(event);
          }}
        />
        <Input
          id={`${id}-extension`}
          aria-label="Extension"
          inputMode="numeric"
          placeholder="1001"
          autoComplete="off"
          className="font-mono"
          aria-invalid={!!extensionError}
          aria-describedby={describedBy(extensionError && `${id}-extension-error`)}
          {...register(`${path}.extension`)}
        />
      </div>
      <FieldError id={`${id}-name-error`} className="@min-[50rem]/depts:order-last @min-[50rem]/depts:col-span-full">
        {nameError}
      </FieldError>
      <FieldError id={`${id}-extension-error`} className="@min-[50rem]/depts:order-last @min-[50rem]/depts:col-span-full">
        {extensionError}
      </FieldError>

      {/*
        How it takes a transfer: one line where there's room for it, stacked on a phone. Send notes keeps the width of
        its three choices on a cold row too, so the columns line up from row to row.
      */}
      <div className="@container pt-2 sm:mr-10 @min-[50rem]/depts:contents">
        <div className="@min-[50rem]/depts:contents grid items-start gap-x-3 gap-y-3 @min-[24rem]:grid-cols-[auto_minmax(0,1fr)] @min-[40rem]:grid-cols-[auto_minmax(0,1fr)_17rem]">
          <Controller
            control={control}
            name={`${path}.ring`}
            render={({ field }) => (
              <Segmented
                legend="Rings"
                labelledBy={rowLabelId}
                name={`${id}-ring`}
                choices={RINGS}
                value={field.value}
                inputRef={field.ref}
                invalid={!!ringError}
                describedBy={describedBy(ringError && `${id}-ring-error`)}
                className="@min-[24rem]:col-span-2 @min-[40rem]:col-span-3 @min-[50rem]/depts:col-span-1"
                error={<FieldError id={`${id}-ring-error`}>{ringError}</FieldError>}
                onChange={(next) => {
                  field.onChange(next);
                  clearErrors(`${path}.ring`);
                }}
              />
            )}
          />

          <Controller
            control={control}
            name={`${path}.transfer`}
            render={({ field }) => (
              <Segmented
                legend="Transfer"
                labelledBy={rowLabelId}
                name={`${id}-transfer`}
                choices={TRANSFERS}
                value={field.value}
                inputRef={field.ref}
                invalid={!!transferError}
                describedBy={describedBy(HELP_ID, transferError && `${id}-transfer-error`)}
                error={<FieldError id={`${id}-transfer-error`}>{transferError}</FieldError>}
                onChange={(next) => {
                  field.onChange(next);
                  // Nobody is asked on a cold transfer, so no notes go until someone chooses Always.
                  if (next === "cold" && getValues(`${path}.send_notes`) === "ask") {
                    setValue(`${path}.send_notes`, "never", { shouldDirty: true });
                  }
                  clearErrors([`${path}.transfer`, `${path}.send_notes`]);
                }}
              />
            )}
          />

          <div className="min-w-0">
            <label id={`${id}-email-label`} htmlFor={`${id}-email`} className={OPTION_LABEL}>
              Notes email
            </label>
            <Input
              id={`${id}-email`}
              aria-labelledby={`${id}-email-label ${rowLabelId}`}
              type="email"
              inputMode="email"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder="team@company.com"
              aria-invalid={!!emailError}
              aria-describedby={describedBy(emailError && `${id}-email-error`)}
              {...emailField}
              onChange={(event) => {
                const had = !!getValues(`${path}.notes_email`).trim();
                const has = !!event.target.value.trim();
                if (had && !has) {
                  // No email, no notes, until it's typed again.
                  sendBeforeClear.current = getValues(`${path}.send_notes`);
                  setValue(`${path}.send_notes`, "never", { shouldDirty: true });
                } else if (!had && has) {
                  // The choice the row had before its email was cleared. A row that was on Never for want of an
                  // email asks the colleague when it's warm, the spec's default. A cold row can't ask.
                  const warm = getValues(`${path}.transfer`) === "warm";
                  const next = sendBeforeClear.current ?? (warm ? "ask" : "never");
                  sendBeforeClear.current = null;
                  setValue(`${path}.send_notes`, next === "ask" && !warm ? "never" : next, { shouldDirty: true });
                }
                if (has !== had) clearErrors(`${path}.send_notes`);
                return emailField.onChange(event);
              }}
            />
            <FieldError id={`${id}-email-error`} className="mt-1">
              {emailError}
            </FieldError>
          </div>

          <Controller
            control={control}
            name={`${path}.send_notes`}
            render={({ field }) => (
              <Segmented
                legend="Send notes"
                labelledBy={rowLabelId}
                name={`${id}-send-notes`}
                // "Ask the colleague" is only for a warm transfer, where the receptionist asks.
                choices={cold ? SEND_NOTES.filter((choice) => choice.value !== "ask") : SEND_NOTES}
                value={field.value}
                inputRef={field.ref}
                disabled={!hasEmail}
                invalid={!!sendError}
                describedBy={describedBy(!hasEmail && `${id}-send-hint`, sendError && `${id}-send-error`)}
                className="@min-[24rem]:col-span-2 @min-[40rem]:col-span-1"
                error={
                  <>
                    {!hasEmail && (
                      <p id={`${id}-send-hint`} className="mt-1 text-xs text-muted-foreground">
                        Add a notes email first.
                      </p>
                    )}
                    <FieldError id={`${id}-send-error`} className="mt-1">
                      {sendError}
                    </FieldError>
                  </>
                }
                onChange={(next) => {
                  field.onChange(next);
                  clearErrors(`${path}.send_notes`);
                }}
              />
            )}
          />
        </div>
      </div>
      {/* Last in the row, so Tab reaches it after the department's settings. Stacked, it sits at the top right,
          over the empty end of the name and extension line; on one line it takes the last column. */}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="absolute top-4 right-0 text-muted-foreground group-first/dept:top-0 hover:text-destructive @min-[50rem]/depts:static"
        aria-label={`Remove ${label}`}
        data-remove-department=""
        onClick={onRemove}
      >
        <Trash2Icon aria-hidden="true" />
      </Button>
    </li>
  );
}

type Choice<T extends string> = { value: T; label: string };

/**
 * A segmented choice made of native radios, so it is one tab stop and the arrow keys move the choice. The chosen
 * segment is filled, as the dashboard's quick dates are. Each segment is a 44px target on phones.
 */
function Segmented<T extends string>({
  legend,
  labelledBy,
  name,
  choices,
  value,
  onChange,
  inputRef,
  disabled = false,
  invalid = false,
  describedBy: description,
  error,
  className,
}: {
  legend: string;
  /** Text that finishes the group's name after the legend, e.g. "for billing". */
  labelledBy?: string;
  name: string;
  choices: Array<Choice<T>>;
  value: T;
  onChange: (value: T) => void;
  /** Where focus goes for an error: the chosen radio, or the first. */
  inputRef: Ref<HTMLInputElement>;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
  /** Shown under the choices: a hint, an error. */
  error?: ReactNode;
  className?: string;
}) {
  const focusIndex = Math.max(
    0,
    choices.findIndex((choice) => choice.value === value),
  );
  return (
    <div className={cn("min-w-0", className)}>
      <fieldset
        role="radiogroup"
        disabled={disabled}
        aria-labelledby={labelledBy ? `${name}-legend ${labelledBy}` : undefined}
        aria-invalid={invalid || undefined}
        aria-describedby={description}
      >
        <legend id={`${name}-legend`} className={OPTION_LABEL}>
          {legend}
        </legend>
        <div
          className={cn(
            "flex w-full overflow-hidden rounded-lg border bg-card @min-[24rem]:w-fit",
            invalid && "border-destructive ring-3 ring-destructive/20",
            disabled && "opacity-50",
          )}
        >
          {choices.map((choice, i) => (
            <label
              key={choice.value}
              className={cn(
                // 30px from 640px, so with its border the control lines up with the 32px email field beside it.
                "flex min-h-11 flex-1 items-center justify-center px-3 py-1.5 text-center text-sm whitespace-nowrap transition-colors sm:min-h-0 sm:py-[5px] @min-[24rem]:flex-none",
                // Drawn inside, in the segment's own text colour, so it shows on a chosen segment as on the others.
                "has-focus-visible:outline-2 has-focus-visible:-outline-offset-4 has-focus-visible:outline-current",
                disabled ? "cursor-not-allowed" : "cursor-pointer",
                choice.value === value
                  ? "bg-primary font-semibold text-primary-foreground"
                  : cn("text-muted-foreground", !disabled && "hover:bg-muted hover:text-foreground"),
              )}
            >
              <input
                ref={i === focusIndex ? inputRef : undefined}
                type="radio"
                className="sr-only"
                name={name}
                value={choice.value}
                checked={choice.value === value}
                onChange={() => onChange(choice.value)}
              />
              {choice.label}
            </label>
          ))}
        </div>
      </fieldset>
      {error}
    </div>
  );
}
