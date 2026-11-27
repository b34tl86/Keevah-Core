import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderHook } from "@testing-library/react";
import { PRINT_PAGE, printPage, usePrintLightTheme } from "./print";

const html = document.documentElement;
it("prints in the light theme and puts the dark one back after", () => {
  html.classList.add("dark");
  const { unmount } = renderHook(() => usePrintLightTheme());
  window.dispatchEvent(new Event("beforeprint"));
  expect(html.classList.contains("dark")).toBe(false);
  window.dispatchEvent(new Event("afterprint"));
  expect(html.classList.contains("dark")).toBe(true);
  unmount();
  html.classList.remove("dark");
});
it("leaves a light page light", () => {
  renderHook(() => usePrintLightTheme());
  window.dispatchEvent(new Event("beforeprint"));
  window.dispatchEvent(new Event("afterprint"));
  expect(html.classList.contains("dark")).toBe(false);
});
it("the print stylesheet hides the shell and keeps colours, on a report only", () => {
  const css = readFileSync(resolve(__dirname, "../../index.css"), "utf8");
  const print = css.slice(css.indexOf("@media print"));
  expect(print).toMatch(/:has\(\.report-print\)[^{]*\[data-slot="sidebar"\][^{]*\{[^}]*display:\s*none/);
  expect(print).toMatch(/\.report-print \*[^{]*\{[^}]*print-color-adjust:\s*exact/);
  expect(print).toMatch(/\.report-print \[data-slot="table-container"\][^{]*\{[^}]*overflow:\s*visible/);
  // Heads and cells wrap in print, smaller and without the screen's letter-spacing, so every column fits the page.
  expect(print).toMatch(/\.report-print \[data-slot="table"\] th,\s*\.report-print \[data-slot="table"\] td\s*\{[^}]*white-space:\s*normal/);
  expect(print).toMatch(/\.report-print \[data-slot="table"\]\s*\{[^}]*font-size:/);
  expect(print).toMatch(/\.report-print \[data-slot="table-head"\]\s*\{[^}]*letter-spacing:\s*0/);
  // Every rule is the report's: other pages print as they always have.
  const rules = [...print.slice(print.indexOf("{") + 1).matchAll(/([^{}]+)\{[^{}]*\}/g)].map((m) => m[1]!);
  expect(rules.length).toBeGreaterThan(0);
  for (const part of rules.flatMap((selector) => selector.split(","))) expect(part.trim(), part).toContain("report-print");
  expect(print).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
});
it("the report's page is A4 landscape, as its PDF is", () => {
  expect(PRINT_PAGE).toMatch(/@page\s*\{[^}]*size:\s*A4 landscape/);
});
it("prints on the report's paper", () => {
  expect(printPage({ orientation: "portrait", paper: "letter" })).toBe("@media print { @page { size: Letter portrait; margin: 12mm } }");
  expect(printPage({ orientation: "landscape", paper: "a4" })).toBe(PRINT_PAGE);
  expect(printPage()).toBe(PRINT_PAGE);
  expect(PRINT_PAGE).toBe("@media print { @page { size: A4 landscape; margin: 12mm } }");
});
