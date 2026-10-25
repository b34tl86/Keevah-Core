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
