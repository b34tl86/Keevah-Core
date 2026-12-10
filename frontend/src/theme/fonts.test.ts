import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { FONT_FAMILY, FONT_SHEETS, loadFontSheets } from "./fonts";

// Every font link, previews (loadFontSheets) and the organisation's own (applyBranding) alike.
const links = () => [...document.querySelectorAll<HTMLLinkElement>("link[data-font-preview],link[data-org-font]")];
const hrefs = () => links().map((l) => l.getAttribute("href"));

afterEach(() => {
  for (const l of links()) l.remove();
});

describe("bundled fonts", () => {
  it("names each typeface's family, and the uploaded one Keevah Org Font", () => {
    expect(FONT_FAMILY).toEqual({
      fira_sans: "Fira Sans",
      inter: "Inter",
      ibm_plex_sans: "IBM Plex Sans",
      noto_sans: "Noto Sans",
      ibm_plex_sans_arabic: "IBM Plex Sans Arabic",
      uploaded: "Keevah Org Font",
    });
  });

  it("has four sheets, 400 to 700, for each bundled font, and none for Fira Sans, which index.css loads", () => {
    expect(Object.keys(FONT_SHEETS)).toEqual(["inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic"]);
    for (const sheets of Object.values(FONT_SHEETS)) {
      expect(sheets).toHaveLength(4);
      expect(new Set(sheets).size).toBe(4);
    }
    expect(new Set(Object.values(FONT_SHEETS).flat()).size).toBe(16);
  });

  it("loadFontSheets twice adds each link once", () => {
    loadFontSheets("inter");
    loadFontSheets("inter");
    expect(hrefs()).toEqual(FONT_SHEETS.inter);
    expect(links().every((l) => l.rel === "stylesheet" && l.parentElement === document.head)).toBe(true);
  });

  it("marks its links as previews, not as the organisation's font, so applying a look leaves them alone", () => {
    loadFontSheets("inter");
    expect(document.querySelectorAll("link[data-font-preview]")).toHaveLength(4);
    expect(document.querySelectorAll("link[data-org-font]")).toHaveLength(0);
  });

  it("loads only the weights asked for, and adds the rest later without repeating any", () => {
    loadFontSheets("noto_sans", [400]);
    expect(hrefs()).toEqual([FONT_SHEETS.noto_sans[0]]);
    loadFontSheets("noto_sans", [400, 700]);
    expect(hrefs()).toEqual([FONT_SHEETS.noto_sans[0], FONT_SHEETS.noto_sans[3]]);
  });

  it("adds nothing for Fira Sans or an uploaded font", () => {
    loadFontSheets("fira_sans");
    loadFontSheets("uploaded");
    expect(links()).toHaveLength(0);
  });

  it("puts the organisation's font first in the page's stack, with Fira Sans behind it", () => {
    const css = readFileSync(resolve(__dirname, "../index.css"), "utf8");
    expect(css).toContain('--font-sans: var(--org-font, "Fira Sans"), ui-sans-serif, system-ui, sans-serif;');
  });
});
