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

const LINK = "link[data-org-font]";

function addSheet(href: string) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.setAttribute("data-org-font", "");
  link.setAttribute("href", href);
  document.head.appendChild(link);
}

const linked = () => [...document.querySelectorAll<HTMLLinkElement>(LINK)];

/** Links a bundled font's sheets (all four weights, or those given) unless they're already linked. Nothing for
 *  Fira Sans, which index.css loads, or for an uploaded font. */
export function loadFontSheets(key: FontKey, weights: number[] = WEIGHTS): void {
  if (!Object.hasOwn(FONT_SHEETS, key)) return;
  const sheets = FONT_SHEETS[key as BundledKey];
  const have = new Set(linked().map((l) => l.getAttribute("href")));
  for (const [i, href] of sheets.entries()) {
    if (weights.includes(WEIGHTS[i]!) && !have.has(href)) {
      addSheet(href);
      have.add(href);
    }
  }
}

/** Makes the font links exactly `hrefs`: adds the missing ones and removes the rest, so a font left behind by a
 *  previous organisation (or by theme-init.js) doesn't stay loaded. */
export function syncFontSheets(hrefs: readonly string[]): void {
  const wanted = new Set(hrefs);
  const have = new Set<string | null>();
  for (const l of linked()) {
    const href = l.getAttribute("href");
    if (!wanted.has(href ?? "") || have.has(href)) l.remove();
    else have.add(href);
  }
  for (const href of hrefs) {
    if (!have.has(href)) addSheet(href);
    have.add(href);
  }
}
