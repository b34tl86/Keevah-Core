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

let display: Intl.DisplayNames | null | undefined;
/** The English name from the browser (so "de" is German); the upper-case code when it has none. */
export function languageName(code: string): string {
  try {
    display ??= new Intl.DisplayNames(["en"], { type: "language" });
    const name = display.of(code);
    if (name && name !== code) return name;
  } catch {
    // fall through to the code
  }
  return code.toUpperCase();
}

export const languageNames = (codes: string[]): string => codes.map(languageName).join(", ");

/** "Spoken in Arabic" for a call that was not English only; null when there is nothing to say. */
export function spokenBadge(codes: string[] | null | undefined): string | null {
  if (!codes?.length || (codes.length === 1 && codes[0] === "en")) return null;
  return `Spoken in ${languageNames(codes)}`;
}
