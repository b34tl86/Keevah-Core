import { useUser } from "@/auth/auth";
import { cn } from "@/lib/utils";

/** The organisation's logo, or nothing (the Keevah wordmark stays). Both variants are in the page and CSS picks
 *  one by theme, so a theme switch never re-renders. Without a dark logo the light one sits on a light plate. */
export function BrandLogo({ className }: { className?: string }) {
  const user = useUser();
  const b = user.active?.branding;
  const light = b?.logo_light_url;
  const dark = b?.logo_dark_url;
  if (!light && !dark) return null;
  const name = user.active?.tenant_name ?? "";
  const img = "max-h-8 w-auto max-w-full object-contain";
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
