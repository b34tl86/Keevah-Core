/**
 * Turn a ?next= value into a same-origin path, or "/". Blocks open redirects such as
 * //evil.com, /\evil.com, https://evil.com and javascript: URLs, and never returns to /login.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || /^\/[/\\]/.test(raw)) return "/";
  try {
    const url = new URL(raw, window.location.origin);
    if (url.origin !== window.location.origin) return "/";
    if (url.pathname === "/login" || url.pathname.startsWith("/login/")) return "/";
    return url.pathname + url.search + url.hash;
  } catch {
    return "/";
  }
}

/** The /login URL that brings the user back to where they are now. */
export function loginUrlFor(location: { pathname: string; search: string; hash: string }): string {
  const here = location.pathname + location.search + location.hash;
  return here === "/" || here.startsWith("/login") ? "/login" : `/login?next=${encodeURIComponent(here)}`;
}
