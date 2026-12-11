// What Keevah says under a colour field when it moved the colour to keep text on it readable (#22).
// In light mode Brand and Sidebar are darkened under white text and Accent is lightened under dark text; dark mode
// turns each round.

export type ColourKind = "brand" | "sidebar" | "accent";

/** The note for a colour as given and as used in `mode`, or null when it's used as given. */
export function adjustmentNote(kind: ColourKind, mode: "light" | "dark", given: string, adjusted: string): string | null {
  if (given.toLowerCase() === adjusted.toLowerCase()) return null;
  const darkened = (kind === "accent") === (mode === "dark");
  const said = `${darkened ? "darkened" : "lightened"} to ${adjusted} so text on it stays readable.`;
  return mode === "dark" ? `In dark mode: ${said}` : said.charAt(0).toUpperCase() + said.slice(1);
}
