import { useBranding } from "@/auth/use-branding";
import { cn } from "@/lib/utils";

/** The organisation's logo, or nothing (the Keevah wordmark stays). On the page (`surface="page"`) both variants are
 *  in the page and CSS picks one by theme, so a theme switch never re-renders; without a dark logo the light one sits
 *  on a light plate in the dark theme. On a dark surface in both themes (`surface="dark"`: the sidebar), the dark
 *  logo is used, else the light one on a light plate. */
export function BrandLogo({ className, surface = "page" }: { className?: string; surface?: "page" | "dark" }) {
  const { branding: b, name } = useBranding();
  const light = b?.logo_light_url;
  const dark = b?.logo_dark_url;
  if (!light && !dark) return null;
  const img = "max-h-8 w-auto max-w-full object-contain";
  const plate = "rounded bg-white p-0.5";
  if (surface === "dark") {
    return dark ? (
      <img src={dark} alt={name} className={cn(img, className)} />
    ) : (
      <img src={light!} alt={name} className={cn(img, plate, className)} />
    );
  }
  return (
    <>
      {light && (
        <img
          src={light}
          alt={name}
          className={cn(img, dark ? "dark:hidden" : "dark:rounded dark:bg-white dark:p-0.5", className)}
        />
      )}
      {dark && <img src={dark} alt={name} className={cn(img, light && "hidden dark:block", className)} />}
    </>
  );
}
