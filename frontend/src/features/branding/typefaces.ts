// The typefaces by name, as the Branding page and the audit log say them, and the font stack each is drawn in (#22).
import { FONT_FAMILY, type FontKey } from "@/theme/fonts";

/** The uploaded files' family while they're only being looked at in Settings (the dashboard's is "Keevah Org Font"). */
export const PREVIEW_FAMILY = "Keevah Org Font Preview";

/** "Inter", "Uploaded font"; a key this build doesn't know, as it is. */
export function typefaceLabel(key: string): string {
  if (key === "uploaded") return "Uploaded font";
  return Object.hasOwn(FONT_FAMILY, key) ? FONT_FAMILY[key as FontKey] : key;
}

/** The CSS font stack for a typeface key, with Fira Sans and the system fonts behind it. */
export function fontStack(key: string): string {
  const family = key === "uploaded" ? PREVIEW_FAMILY : Object.hasOwn(FONT_FAMILY, key) ? FONT_FAMILY[key as FontKey] : "Fira Sans";
  return `${family === "Fira Sans" ? "" : `"${family}", `}"Fira Sans", ui-sans-serif, system-ui, sans-serif`;
}
