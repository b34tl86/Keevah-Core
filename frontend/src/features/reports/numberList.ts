// A pasted or uploaded list of caller numbers, for one run only: never saved, never in the URL.
// The server normalises and checks the list again (registry.check); this is what the screen can tell before sending.

/** The server's limits (MAX_NUMBERS in backend/schemas/reports.py, the body limit under /api/reports). */
export const MAX_NUMBERS = 5_000;
export const MAX_FILE_BYTES = 1_048_576;

const SEPARATOR = /\r\n|[\n\r,;\t]/;
// Digits in any script, spaces and + ( ) . -: what a number is written with.
const NUMBER = /^[\p{Nd} +().-]+$/u;
const DIGIT = /\p{Nd}/gu;
const MIN_DIGITS = 7;

const digitsOf = (text: string): string[] => text.match(DIGIT) ?? [];

/**
 * Numbers one per line, or separated by commas, semicolons or tabs. A token is a number when it is written only with
 * digits, spaces and + ( ) . - and has at least 7 digits; each other non-empty token (a heading, "anonymous", an
 * extension) is counted as unreadable. Exact repeats are dropped. `tooMany` is more than the server takes.
 */
export function parseNumberList(text: string): { numbers: string[]; unreadable: number; tooMany: boolean } {
  const numbers = new Set<string>();
  let unreadable = 0;
  for (const raw of text.split(SEPARATOR)) {
    const token = raw.trim();
    if (!token) continue;
    if (NUMBER.test(token) && digitsOf(token).length >= MIN_DIGITS) numbers.add(token);
    else unreadable += 1;
  }
  return { numbers: [...numbers], unreadable, tooMany: numbers.size > MAX_NUMBERS };
}

/** A chosen file's text, refused before it is read when it is over 1 MB. */
export async function readNumberFile(file: File): Promise<string> {
  if (file.size > MAX_FILE_BYTES) throw new Error("Choose a file of up to 1 MB.");
  return file.text();
}

// The server's phone_numbers.e164, for the list's tokens (which hold no SIP address or channel name to strip).
const DEFAULT_COUNTRY_CODE = "971";
const COUNTRY_CODE = /^[1-9][0-9]{0,2}$/;
const PLUS = /\+\s*\p{Nd}/u;

/**
 * A typed number as E.164 with the organisation's country code ("0501234567" and "+971 50 123 4567" are both
 * "+971501234567"), or null when it isn't a phone number. Mirrors the server's e164, which the list goes through.
 */
export function normaliseNumber(text: string, countryCode?: string | null): string | null {
  const code = countryCode && COUNTRY_CODE.test(countryCode) ? countryCode : DEFAULT_COUNTRY_CODE;
  let digits = digitsOf(text).join("");
  const length = (s: string) => [...s].length; // code points, as Python's len
  if (length(digits) < MIN_DIGITS) return null;
  if (digits.startsWith("00")) digits = digits.slice(2);
  else if (!PLUS.test(text)) { // a "+" means it is written with its country code
    if (digits.startsWith("0")) digits = code + digits.slice(1);
    else if (!(digits.startsWith(code) && length(digits) - code.length >= MIN_DIGITS) && length(digits) <= 10) digits = code + digits;
  }
  const n = length(digits);
  return n >= 8 && n <= 15 && !digits.startsWith("0") ? `+${digits}` : null;
}

/** How many numbers the server will match the list on: each in standard form once (caller_numbers.normalise_list). */
export function countNumbers(numbers: readonly string[], countryCode?: string | null): number {
  const found = numbers.map((n) => normaliseNumber(n, countryCode)).filter((n) => n !== null);
  return new Set(found).size;
}
