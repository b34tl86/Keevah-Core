// Small helpers for the words Keevah shows. The server says the same words: backend/services/wording.py.

/**
 * `name` made possessive, the same way as the server: a name ending in "s" or "S" takes only an apostrophe
 * ("Inkas Armored Vehicles'"); any other name takes "'s" ("Acme's"). Spaces around it are trimmed first.
 */
export function possessive(name: string): string {
  const trimmed = name.trim();
  return /[sS]$/.test(trimmed) ? `${trimmed}'` : `${trimmed}'s`;
}
