import { signinPath } from "@/theme/branding";

/**
 * Turn a ?next= value into a same-origin path, or "/". Blocks open redirects such as
 * //evil.com, /\evil.com, https://evil.com and javascript: URLs, and never returns to a sign-in page.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || /^\/[/\\]/.test(raw)) return "/";
  try {
    const url = new URL(raw, window.location.origin);
    if (url.origin !== window.location.origin) return "/";
    if (isSigninPath(url.pathname)) return "/";
    return url.pathname + url.search + url.hash;
  } catch {
    return "/";
  }
}

/** /login, /login/…, /o and /o/…, in any case: the router matches case-insensitively. */
export const isSigninPath = (path: string) => /^\/(login|o)(\/|$)/i.test(path);

/** The sign-in URL that brings the user back to where they are now. */
export function loginUrlFor(location: { pathname: string; search: string; hash: string }): string {
  const here = location.pathname + location.search + location.hash;
  const base = signinPath();
  return here === "/" || isSigninPath(location.pathname) ? base : `${base}?next=${encodeURIComponent(here)}`;
}
