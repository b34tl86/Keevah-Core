// Small helpers for the words Keevah shows. The server says the same words: backend/services/wording.py.

/**
 * `name` made possessive, the same way as the server: a name ending in "s" or "S" takes only an apostrophe
 * ("Inkas Armored Vehicles'"); any other name takes "'s" ("Acme's"). Spaces around it are trimmed first, and a name already ending in "'s" is left as it is.
 */
export function possessive(name: string): string {
  const trimmed = name.trim();
  if (/['\u2019][sS]$/.test(trimmed)) return trimmed; // already possessive: "Lloyd's"
  return /[sS]$/.test(trimmed) ? `${trimmed}'` : `${trimmed}'s`;
}
