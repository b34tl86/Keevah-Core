// Printing a report: the page prints as the PDF reads, in the light theme whatever the screen shows.
import { useEffect } from "react";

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
