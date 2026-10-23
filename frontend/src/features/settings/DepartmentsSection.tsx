import { PlusIcon, Trash2Icon } from "lucide-react";
import { useEffect, useRef } from "react";
import { useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  describedBy,
  isBlankRow,
  MAX_DEPARTMENTS,
  normaliseDepartmentName,
  type SettingsPath,
  type SettingsValues,
} from "./settings-form";
import { SettingsSection } from "./SettingsSection";

const ROW_GRID = "grid grid-cols-[minmax(0,1fr)_minmax(0,7rem)_2rem] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_10rem_2rem]";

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

export function DepartmentsSection({
  form,
  savedNames,
}: {
  form: UseFormReturn<SettingsValues>;
  /** Department names currently saved on the server. Removing one of these asks first. */
  savedNames: ReadonlySet<string>;
}) {
  const { control, register, setValue, getValues } = form;
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "departments" });
  const rows = useWatch({ control, name: "departments" }) ?? [];
  const confirm = useConfirm();
  const listRef = useRef<HTMLUListElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const afterRemove = useRef<number | null>(null);
  const atLimit = fields.length >= MAX_DEPARTMENTS;
  const listError = errors.departments?.message ?? errors.departments?.root?.message;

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

  const removeRow = async (index: number) => {
    const name = normaliseDepartmentName(getValues(`departments.${index}.name`) ?? "");
    if (name && savedNames.has(name)) {
      const ok = await confirm({
        title: `Remove ${name}?`,
        description: `Callers asking for ${name} will go to the fallback extension.`,
        confirmLabel: "Remove",
        destructive: true,
      });
      if (!ok) return;
    }
    afterRemove.current = index;
    remove(index);
  };

  const addRow = () =>
    append({ name: "", extension: "" }, { shouldFocus: true, focusName: `departments.${fields.length}.name` });

  return (
    <SettingsSection
      id="departments"
      title="Departments"
      description="Warm-transfer targets the receptionist can offer callers."
    >
      <div className="space-y-4">
        {fields.length === 0 ? (
          <p className="rounded-lg border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
            No departments yet. Callers who ask for a team go to the fallback extension.
          </p>
        ) : (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              Names are saved in lowercase with underscores: “Sales Team” becomes{" "}
              <span className="font-mono text-foreground">sales_team</span>.
            </p>
            {/* Visible column labels; each input carries the same name as its aria-label. */}
            <div aria-hidden="true" className={`${ROW_GRID} text-sm font-medium`}>
              <span>Department name</span>
              <span>Extension</span>
            </div>
            <ul ref={listRef} className="space-y-2">
              {fields.map((field, index) => {
                const nameError = errors.departments?.[index]?.name?.message;
                const extensionError = errors.departments?.[index]?.extension?.message;
                const nameId = `dept-${field.id}-name`;
                const extensionId = `dept-${field.id}-extension`;
                const namePath = `departments.${index}.name` as const;
                const nameField = register(namePath);
                const label = rows[index]?.name?.trim() || `department ${index + 1}`;
                return (
                  <li key={field.id} className="space-y-1">
                    <div className={ROW_GRID}>
                      <Input
                        id={nameId}
                        aria-label="Department name"
                        placeholder="e.g. billing"
                        autoComplete="off"
                        autoCapitalize="none"
                        spellCheck={false}
                        aria-invalid={!!nameError}
                        aria-describedby={describedBy(nameError && `${nameId}-error`)}
                        {...nameField}
                        onBlur={(event) => {
                          const normalised = normaliseDepartmentName(event.target.value);
                          if (normalised !== event.target.value) setValue(namePath, normalised, { shouldDirty: true });
                          revalidateOtherNames(form, index, normalised);
                          return nameField.onBlur(event);
                        }}
                      />
                      <Input
                        id={extensionId}
                        aria-label="Extension"
                        inputMode="numeric"
                        placeholder="1001"
                        autoComplete="off"
                        className="font-mono"
                        aria-invalid={!!extensionError}
                        aria-describedby={describedBy(extensionError && `${extensionId}-error`)}
                        {...register(`departments.${index}.extension`)}
                      />
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="text-muted-foreground hover:text-destructive"
                        aria-label={`Remove ${label}`}
                        data-remove-department=""
                        onClick={() => void removeRow(index)}
                      >
                        <Trash2Icon aria-hidden="true" />
                      </Button>
                    </div>
                    <FieldError id={`${nameId}-error`}>{nameError}</FieldError>
                    <FieldError id={`${extensionId}-error`}>{extensionError}</FieldError>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <FieldError>{listError}</FieldError>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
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
