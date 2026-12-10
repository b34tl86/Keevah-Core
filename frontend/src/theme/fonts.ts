// The organisation's typeface (#22). Fira Sans is Keevah's own and index.css always loads it. The four other
// bundled fonts are separate stylesheets, built and hashed by Vite, linked only when an organisation uses one, so
// they cost nothing otherwise. The JS carries only their URLs. An uploaded font comes as @font-face rules instead
// (branding.ts).
import ibmPlexSansArabic400 from "@fontsource/ibm-plex-sans-arabic/400.css?url";
import ibmPlexSansArabic500 from "@fontsource/ibm-plex-sans-arabic/500.css?url";
import ibmPlexSansArabic600 from "@fontsource/ibm-plex-sans-arabic/600.css?url";
import ibmPlexSansArabic700 from "@fontsource/ibm-plex-sans-arabic/700.css?url";
import ibmPlexSans400 from "@fontsource/ibm-plex-sans/400.css?url";
import ibmPlexSans500 from "@fontsource/ibm-plex-sans/500.css?url";
import ibmPlexSans600 from "@fontsource/ibm-plex-sans/600.css?url";
import ibmPlexSans700 from "@fontsource/ibm-plex-sans/700.css?url";
import inter400 from "@fontsource/inter/400.css?url";
import inter500 from "@fontsource/inter/500.css?url";
import inter600 from "@fontsource/inter/600.css?url";
import inter700 from "@fontsource/inter/700.css?url";
import notoSans400 from "@fontsource/noto-sans/400.css?url";
import notoSans500 from "@fontsource/noto-sans/500.css?url";
import notoSans600 from "@fontsource/noto-sans/600.css?url";
import notoSans700 from "@fontsource/noto-sans/700.css?url";

export type FontKey = "fira_sans" | "inter" | "ibm_plex_sans" | "noto_sans" | "ibm_plex_sans_arabic" | "uploaded";
type BundledKey = Exclude<FontKey, "fira_sans" | "uploaded">;

/** The CSS family of each typeface. public/theme-init.js accepts only these from its cache. */
export const FONT_FAMILY: Record<Exclude<FontKey, "uploaded">, string> & { uploaded: "Keevah Org Font" } = {
  fira_sans: "Fira Sans",
  inter: "Inter",
  ibm_plex_sans: "IBM Plex Sans",
  noto_sans: "Noto Sans",
  ibm_plex_sans_arabic: "IBM Plex Sans Arabic",
  uploaded: "Keevah Org Font",
};

/** The weights Keevah uses, in the order of each FONT_SHEETS list. */
const WEIGHTS = [400, 500, 600, 700];

/** Each bundled font's stylesheets for 400, 500, 600 and 700, as built URLs. */
export const FONT_SHEETS: Record<BundledKey, string[]> = {
  inter: [inter400, inter500, inter600, inter700],
  ibm_plex_sans: [ibmPlexSans400, ibmPlexSans500, ibmPlexSans600, ibmPlexSans700],
  noto_sans: [notoSans400, notoSans500, notoSans600, notoSans700],
  ibm_plex_sans_arabic: [ibmPlexSansArabic400, ibmPlexSansArabic500, ibmPlexSansArabic600, ibmPlexSansArabic700],
};

// One <link> per sheet, marked by whoever needs it: data-org-font for the organisation's font (applyBranding, and
// theme-init.js before first paint), data-font-preview for a typeface shown in Settings (loadFontSheets). Each side
// adds and removes only its own mark, and a link goes once neither needs it, so applying a look never drops a
// preview and a sheet both need is linked once.
type Mark = "data-org-font" | "data-font-preview";
const MARKS: Mark[] = ["data-org-font", "data-font-preview"];

const sheetLinks = () =>
  [...document.querySelectorAll<HTMLLinkElement>("link[data-org-font],link[data-font-preview]")];

function mark(href: string, as: Mark) {
  const existing = sheetLinks().find((l) => l.getAttribute("href") === href);
  if (existing) {
    existing.setAttribute(as, "");
    return;
  }
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.setAttribute(as, "");
  link.setAttribute("href", href);
  document.head.appendChild(link);
}

function unmark(link: HTMLLinkElement, as: Mark) {
  link.removeAttribute(as);
  if (!MARKS.some((m) => link.hasAttribute(m))) link.remove();
}

/** Links a bundled font's sheets (all four weights, or those given) as previews, once each. Nothing for Fira Sans,
 *  which index.css loads, or for an uploaded font. applyBranding leaves these alone. */
export function loadFontSheets(key: FontKey, weights: number[] = WEIGHTS): void {
  if (!Object.hasOwn(FONT_SHEETS, key)) return;
  for (const [i, href] of FONT_SHEETS[key as BundledKey].entries())
    if (weights.includes(WEIGHTS[i]!)) mark(href, "data-font-preview");
}

/** Makes the organisation's font links exactly `hrefs`: adds the missing ones and drops the rest, so a font left
 *  behind by a previous organisation (or by theme-init.js) doesn't stay loaded. Previews are kept. */
export function syncFontSheets(hrefs: readonly string[]): void {
  const wanted = new Set(hrefs);
  const kept = new Set<string>();
  for (const l of document.querySelectorAll<HTMLLinkElement>("link[data-org-font]")) {
    const href = l.getAttribute("href") ?? "";
    if (wanted.has(href) && !kept.has(href)) kept.add(href);
    else unmark(l, "data-org-font");
  }
  for (const href of hrefs) if (!kept.has(href)) mark(href, "data-org-font");
}
