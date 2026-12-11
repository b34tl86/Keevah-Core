import { useQuery } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useMemo } from "react";
import { Navigate, Outlet, useLocation, useParams } from "react-router";
import { Spinner } from "@/components/ui/spinner";
import { SHORT_NAME } from "@/theme/branding";
import { loadFontSheets, type FontKey } from "@/theme/fonts";
import { SigninContext, signinLookQuery, useSignin, type SigninValue } from "./signin-look";

const SHEET_LINKS = "link[data-org-signin]";

/**
 * /o/<short name> (#22): an organisation's own sign-in page, with its forgot-password and set-password pages under it.
 * The router matches in any case, so the name is lower-cased before it's checked; one that can't be a short name goes
 * to /login. An unknown name gets the plain look from the server, so its page is Keevah's own at this address.
 *
 * It comes in LoginPage's chunk (router.tsx), and imports only what that chunk already uses: the bundler groups the
 * first download's shared code by which lazy chunks use it, so a chunk of its own, or a new import here such as
 * @/auth/guards, splits that code into more files and costs about 3 KB gzip of first download.
 */
export function OrgSignin() {
  const { short: raw = "" } = useParams();
  const { search } = useLocation();
  const short = raw.toLowerCase();
  if (!SHORT_NAME.test(short)) return <Navigate to={`/login${search}`} replace />;
  return <Branded key={short} short={short} />;
}

/**
 * Any other path under /o/<short name> (/o/acme/login, a typo): the organisation's sign-in page, keeping ?next. The
 * server links the stylesheet for every page path under /o/<short>, and only OrgSignin removes it, so none of them
 * may fall through to the app's own pages.
 */
export function SigninRedirect() {
  const { paths } = useSignin();
  const { search } = useLocation();
  return <Navigate to={paths.signIn + search} replace />;
}

/** Signing in works as on /login: only the look, the welcome line and where the links go differ. */
function Branded({ short }: { short: string }) {
  const look = useQuery(signinLookQuery(short));
  // Before paint, so a client-side visit (after sign-out) gets the look as soon as the sheet loads.
  useLayoutEffect(() => keepStylesheet(`/o/${short}/theme.css`), [short]);
  const font = look.data?.font;
  useEffect(() => {
    if (font) loadFontSheets(font as FontKey);
  }, [font]);
  const value = useMemo<SigninValue>(
    () => ({ short, look: look.data ?? null, paths: { signIn: `/o/${short}`, forgot: `/o/${short}/forgot-password` } }),
    [short, look.data],
  );

  // PublicOnly's spinner. A failed look.json shows the plain page, like an unknown name.
  if (look.isPending) {
    return (
      <div className="flex min-h-svh items-center justify-center" role="status" aria-label="Loading">
        <Spinner className="size-6 text-muted-foreground" />
      </div>
    );
  }
  return (
    <SigninContext value={value}>
      <Outlet />
    </SigninContext>
  );
}

/**
 * Keeps exactly one link to the organisation's stylesheet: the one the server put in index.html for this page, else
 * a new one. Returns the cleanup, which removes every sign-in sheet, so the dashboard after signing in wears only the
 * look of the organisation the person lands in.
 */
function keepStylesheet(href: string): () => void {
  let kept: HTMLLinkElement | null = null;
  for (const link of document.querySelectorAll<HTMLLinkElement>(SHEET_LINKS)) {
    if (!kept && link.getAttribute("href") === href) kept = link;
    else link.remove();
  }
  if (!kept) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.setAttribute("href", href);
    link.setAttribute("data-org-signin", "");
    document.head.appendChild(link);
  }
  return () => {
    for (const link of document.querySelectorAll(SHEET_LINKS)) link.remove();
  };
}
