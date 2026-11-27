// The custom report's columns: an ordered list, each row with its own name and buttons to move or remove it, and a
// select to add another. Everything works from the keyboard: after a move focus stays on the pressed button, after a
// remove it goes to a neighbour's Remove, and a polite live region says what happened.
import { ArrowDownIcon, ArrowUpIcon, XIcon } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { MAX_COLUMNS, MAX_LABEL, type CustomDefinition, type FieldInfo } from "../types";
import { LABEL_CONTROL, addColumn, hasControlCharacters, moveColumn, removeColumn, setLabel } from "./definition";

type Action = "up" | "down" | "remove" | "label";

export function ColumnPicker({ fields, value, onChange }: {
  fields: FieldInfo[];
  value: CustomDefinition;
  onChange: (next: CustomDefinition) => void;
}) {
  const id = useId();
  const [said, setSaid] = useState("");
  const controls = useRef(new Map<string, HTMLElement>());
  // Where focus goes once the parent hands back the changed definition.
  const pending = useRef<{ field: string; action: Action; fallback?: Action } | null>(null);

  const byKey = new Map(fields.map((f) => [f.key, f]));
  // A field the catalogue no longer offers this viewer shows by its key.
  const nameOf = (key: string) => byKey.get(key)?.label ?? key;
  const chosen = new Set(value.columns.map((c) => c.field));
  const addable = fields.filter((f) => !chosen.has(f.key));
  const full = value.columns.length >= MAX_COLUMNS;
  const none = !full && addable.length === 0;
  const count = value.columns.length;

  useLayoutEffect(() => {
    const want = pending.current;
    if (!want) return;
    pending.current = null;
    const el = controls.current.get(`${want.field}:${want.action}`);
    if (el && !(el as HTMLButtonElement).disabled) el.focus();
    else if (want.fallback) controls.current.get(`${want.field}:${want.fallback}`)?.focus();
  }, [value]);

  const ref = (field: string, action: Action) => (el: HTMLElement | null) => {
    const key = `${field}:${action}`;
    if (el) controls.current.set(key, el);
    else controls.current.delete(key);
  };

  function move(index: number, by: -1 | 1) {
    const field = value.columns[index]!.field;
    const action = by < 0 ? "up" : "down";
    pending.current = { field, action, fallback: by < 0 ? "down" : "up" };
    setSaid(`${nameOf(field)} moved to ${index + by + 1} of ${count}`);
    onChange(moveColumn(value, index, by));
  }

  function remove(index: number) {
    const field = value.columns[index]!.field;
    const neighbour = value.columns[index + 1] ?? value.columns[index - 1];
    if (!neighbour) return; // the only column stays
    // With one row left its Remove is off, so focus its name instead.
    pending.current = { field: neighbour.field, action: "remove", fallback: "label" };
    setSaid(`${nameOf(field)} removed`);
    onChange(removeColumn(value, index));
  }

  function add(key: string) {
    const field = byKey.get(key);
    if (!field) return;
    setSaid(`${field.label} added`);
    // The select turns off when this was the last field it could add: focus the new row instead of losing it.
    if (addable.length === 1 || value.columns.length + 1 >= MAX_COLUMNS) pending.current = { field: key, action: "label" };
    onChange(addColumn(value, field));
  }

  return (
    <div className="space-y-3">
      <ol aria-label="Columns" className="divide-y divide-board-rule rounded-md border bg-card">
        {value.columns.map((column, index) => {
          const name = nameOf(column.field);
          const bad = column.label !== null && hasControlCharacters(column.label);
          const errorId = `${id}-error-${index}`;
          return (
            <li key={column.field} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2">
              {/* From lg the form is a 24rem column: the name and its field take the row (about 20 characters
                  showing), and the buttons wrap below as on a phone. */}
              <div className="flex min-w-0 flex-1 basis-full items-center gap-3 sm:basis-0 lg:basis-full">
                <span className="min-w-0 text-sm font-medium break-words sm:w-44 sm:shrink-0 lg:w-36">
                  {name}
                </span>
                <div className="min-w-0 flex-1">
                  <Input
                    ref={ref(column.field, "label")}
                    aria-label={`Name for ${name}`}
                    placeholder={name}
                    maxLength={MAX_LABEL}
                    value={column.label ?? ""}
                    onChange={(e) => onChange(setLabel(value, index, e.target.value))}
                    aria-invalid={bad || undefined}
                    aria-describedby={bad ? errorId : undefined}
                  />
                  {bad && (
                    <FieldError id={errorId} className="mt-1">
                      {LABEL_CONTROL}
                    </FieldError>
                  )}
                </div>
              </div>
              <div className="flex gap-1">
                <Button
                  ref={ref(column.field, "up")}
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Move ${name} up`}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  <ArrowUpIcon aria-hidden="true" />
                </Button>
                <Button
                  ref={ref(column.field, "down")}
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Move ${name} down`}
                  disabled={index === count - 1}
                  onClick={() => move(index, 1)}
                >
                  <ArrowDownIcon aria-hidden="true" />
                </Button>
                <Button
                  ref={ref(column.field, "remove")}
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${name}`}
                  disabled={count <= 1}
                  onClick={() => remove(index)}
                >
                  <XIcon aria-hidden="true" />
                </Button>
              </div>
            </li>
          );
        })}
      </ol>
      <p role="status" aria-live="polite" className="sr-only">
        {said}
      </p>
      <div className="space-y-1.5">
        <label htmlFor={`${id}-add`} className="block text-xs font-medium text-muted-foreground">
          Add a column
        </label>
        <NativeSelect
          id={`${id}-add`}
          className="sm:w-72"
          value=""
          disabled={full || none}
          aria-describedby={full ? `${id}-full` : none ? `${id}-none` : undefined}
          onChange={(e) => add(e.target.value)}
        >
          <option value="">Choose a column</option>
          {addable.map((f) => (
            <option key={f.key} value={f.key}>
              {f.label}
            </option>
          ))}
        </NativeSelect>
        {full && (
          <p id={`${id}-full`} className="text-sm text-muted-foreground">
            You've chosen {MAX_COLUMNS} columns, the most a report can have.
          </p>
        )}
        {none && (
          <p id={`${id}-none`} className="text-sm text-muted-foreground">
            Every column is already in the report.
          </p>
        )}
      </div>
    </div>
  );
}
