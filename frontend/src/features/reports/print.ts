// Printing a report: the page prints as the PDF reads, in the light theme whatever the screen shows.
import { useEffect } from "react";
import type { PageSetup } from "./types";

const PAPER: Record<PageSetup["paper"], string> = { a4: "A4", letter: "Letter" };

/**
 * The report's printed page, on the paper its PDF uses: A4 landscape unless a custom report chose otherwise.
 * Rendered by the report (ReportBody), so only a report prints on it.
 */
export const printPage = ({ orientation, paper }: PageSetup = { orientation: "landscape", paper: "a4" }): string =>
  `@media print { @page { size: ${PAPER[paper]} ${orientation}; margin: 12mm } }`;

/** Every ready-made report's page. */
export const PRINT_PAGE = printPage();

/** Prints in the light theme: takes `dark` off <html> just before printing and puts it back after, if it was there. */
export function usePrintLightTheme(): void {
  useEffect(() => {
    const html = document.documentElement;
    let wasDark = false;
    const before = () => {
      wasDark = html.classList.contains("dark");
      html.classList.remove("dark");
    };
    const after = () => {
      if (wasDark) html.classList.add("dark");
      wasDark = false;
    };
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, []);
}
