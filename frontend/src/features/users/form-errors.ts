// Maps an ApiError's 422 field errors onto a react-hook-form form. Shared by the user and
// organisation dialogs; candidate for lib/ once another feature needs it.
import type { FieldValues, Path, UseFormSetError, UseFormSetFocus } from "react-hook-form";
import { humanize } from "@/lib/format";

/**
 * Sets a "server" error on every field in `fields` that the API rejected and focuses the first
 * one (in `fields` order, which should be DOM order). Returns a message for anything that didn't
 * map to a field on screen, for the form-level banner, or null.
 */
export function applyFieldErrors<T extends FieldValues>(
  form: { setError: UseFormSetError<T>; setFocus: UseFormSetFocus<T> },
  fieldErrors: Record<string, string>,
  fields: readonly Path<T>[],
): string | null {
  const mapped = fields.filter((name) => fieldErrors[name]);
  for (const name of mapped) form.setError(name, { type: "server", message: fieldErrors[name] });
  const first = mapped[0];
  if (first) form.setFocus(first);

  const rest = Object.entries(fieldErrors)
    .filter(([key]) => !(mapped as string[]).includes(key))
    .map(([key, message]) => `${humanize(key)}: ${message}`);
  return rest.length ? rest.join(" ") : null;
}

/** Python's len(): counts code points, so limits match the backend's max_length for emoji etc. */
export function charCount(value: string): number {
  return Array.from(value).length;
}
