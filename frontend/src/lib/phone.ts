// Phone numbers in international format, matching the backend (backend/schemas/common.py Phone).
import { z } from "zod";

export const PHONE_HINT = "Include the country code, for example +971 50 123 4567.";

/** "+971 50-123 4567" or "00971501234567" -> "+971501234567"; blank -> null; anything else -> undefined (invalid). */
export function normalisePhone(value: string): string | null | undefined {
  let digits = value.trim().replace(/[\s\-.()]/g, "");
  if (!digits) return null;
  if (digits.startsWith("00")) digits = `+${digits.slice(2)}`;
  return /^\+[1-9][0-9]{6,14}$/.test(digits) ? digits : undefined;
}

/** A form field: optional, and when filled in it must be an international number. */
export const phoneField = z
  .string()
  .refine((v) => normalisePhone(v) !== undefined, "Enter the number with its country code, like +971 50 123 4567.");

/** "+971501234567" as typed back into a field: unchanged (the stored form is already readable enough). */
export const phoneForField = (phone: string | null | undefined) => phone ?? "";

/**
 * The number to dial ("+971 50 412 8890" -> "+971504128890"); null unless the whole text is one number (digits,
 * spaces, hyphens, brackets, a leading +), as a callback someone left in words ("ask for Sam, after 5") isn't.
 */
export function dialable(value: string): string | null {
  if (!/^\+?[\d\s()-]+$/.test(value.trim())) return null;
  const digits = value.replace(/\D/g, "");
  return digits.length >= 3 ? `${value.trim().startsWith("+") ? "+" : ""}${digits}` : null;
}

// UAE numbers, grouped as they are said: mobiles (5x) and the one-digit area codes (2, 3, 4, 6, 7, 9).
const UAE = [
  { pattern: /^\+971(5\d)(\d{3})(\d{4})$/, format: "+971 $1 $2 $3" },
  { pattern: /^\+971([234679])(\d{3})(\d{4})$/, format: "+971 $1 $2 $3" },
  { pattern: /^0(5\d)(\d{3})(\d{4})$/, format: "0$1 $2 $3" },
  { pattern: /^0([234679])(\d{3})(\d{4})$/, format: "0$1 $2 $3" },
];

/**
 * A UAE number as it's dialled inside the country: "+971501234567" -> "050 123 4567", "+97142345678" ->
 * "04 234 5678". Anything else is shown as formatPhone shows it.
 */
export function formatUaeNational(value: string | null | undefined): string {
  const local = /^\+971(\d{8,9})$/.exec(value?.trim() ?? "")?.[1];
  return local ? formatPhone(`0${local}`) : formatPhone(value);
}

/**
 * A phone number as people read it: "+971505550101" -> "+971 50 555 0101", "0505550101" -> "050 555 0101". A UAE
 * number written with spaces or hyphens, or without its "+" ("971…", "00971…"), is regrouped the same way. Anything else (an extension, another country's
 * number, "anonymous", words) is shown exactly as given.
 */
export function formatPhone(value: string | null | undefined): string {
  if (!value) return "";
  if (!/^\+?[\d\s-]+$/.test(value.trim())) return value;
  let compact = value.replace(/[\s-]/g, "");
  // The country code without its "+": "971505550101", or dialled out as "00971505550101".
  if (compact.startsWith("00971")) compact = `+${compact.slice(2)}`;
  else if (compact.startsWith("971")) compact = `+${compact}`;
  for (const { pattern, format } of UAE) if (pattern.test(compact)) return compact.replace(pattern, format);
  return value;
}
