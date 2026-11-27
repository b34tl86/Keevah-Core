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

