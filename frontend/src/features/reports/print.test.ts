import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderHook } from "@testing-library/react";
import { usePrintLightTheme } from "./print";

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
it("the print stylesheet sets the page, hides the shell and keeps colours", () => {
  const css = readFileSync(resolve(__dirname, "../../index.css"), "utf8");
  const print = css.slice(css.indexOf("@media print"));
  expect(print).toMatch(/@page\s*\{[^}]*size:\s*A4 landscape/);
  expect(print).toMatch(/\[data-slot="sidebar"\][^{]*\{[^}]*display:\s*none/);
  expect(print).toMatch(/print-color-adjust:\s*exact/);
  expect(print).toMatch(/\[data-slot="table-container"\][^{]*\{[^}]*overflow:\s*visible/);
});
