// Languages a call can be spoken in (#54). The filter offers this fixed list; any other code still gets a badge.
export const LANGUAGES = [
  { code: "ar", name: "Arabic" },
  { code: "en", name: "English" },
  { code: "hi", name: "Hindi" },
  { code: "ur", name: "Urdu" },
  { code: "tl", name: "Tagalog" },
  { code: "fr", name: "French" },
  { code: "ru", name: "Russian" },
  { code: "zh", name: "Chinese" },
] as const;

const NAMES: Record<string, string> = Object.fromEntries(LANGUAGES.map((l) => [l.code, l.name]));

export const languageName = (code: string): string => NAMES[code] ?? code.toUpperCase();

export const languageNames = (codes: string[]): string => codes.map(languageName).join(", ");

/** "Spoken in Arabic" for a call that was not English only; null when there is nothing to say. */
export function spokenBadge(codes: string[] | null | undefined): string | null {
  if (!codes?.length || (codes.length === 1 && codes[0] === "en")) return null;
  return `Spoken in ${languageNames(codes)}`;
}
