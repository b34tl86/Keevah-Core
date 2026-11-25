// Printing a report: the page prints as the PDF reads, in the light theme whatever the screen shows.
import { useEffect } from "react";

/** The report's printed page, A4 landscape as its PDF is. Rendered by the report, so only a report prints on it. */
export const PRINT_PAGE = "@media print { @page { size: A4 landscape; margin: 12mm } }";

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
