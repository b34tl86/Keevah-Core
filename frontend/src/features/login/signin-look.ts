// An organisation's own sign-in page (#22): what /o/<short name>/look.json says, checked, and the context the sign-in
// pages read their logo, welcome line and links from. Only the sign-in pages load this (lazy routes).
import { queryOptions } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { api } from "@/lib/api";
import { BRAND_CACHE_KEY, SHORT_NAME } from "@/theme/branding";
import { FONT_SHEETS } from "@/theme/fonts";

/** GET /o/<short>/look.json: the same plain answer for every name without a look (backend/services/signin_page.py). */
export interface SigninLook {
  branded: boolean;
  welcome: string | null;
  logo_light_url: string | null;
  logo_dark_url: string | null;
  /** A bundled typeface's key (FONT_SHEETS), whose sheets the page links; theme.css names the family. */
  font: string | null;
}

const PLAIN: SigninLook = { branded: false, welcome: null, logo_light_url: null, logo_dark_url: null, font: null };
const WELCOME_MAX = 120;
/** A logo's file under /o/<short>/logo/, as the server names it: variant and content hash. */
const LOGO_FILE = /^(?:light|dark)\.[0-9a-f]{16}\.png$/;

function logoUrl(value: unknown, short: string): string | null {
  const dir = `/o/${short}/logo/`;
  return typeof value === "string" && SHORT_NAME.test(short) && value.startsWith(dir) && LOGO_FILE.test(value.slice(dir.length))
    ? value
    : null;
}

/**
 * look.json as the page may use it. The answer is untrusted: logos only on this organisation's logo route, a bundled
 * typeface only, a welcome line only as a string of up to 120 characters (code points, as the server counts them).
 * Anything else, or an answer that isn't branded, is plain.
 */
export function cleanLook(raw: unknown, short: string): SigninLook {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return PLAIN;
  const r = raw as Record<string, unknown>;
  if (r.branded !== true) return PLAIN;
  const welcome = typeof r.welcome === "string" && r.welcome && [...r.welcome].length <= WELCOME_MAX ? r.welcome : null;
  const font = typeof r.font === "string" && Object.hasOwn(FONT_SHEETS, r.font) ? r.font : null;
  return {
    branded: true,
    welcome,
    logo_light_url: logoUrl(r.logo_light_url, short),
    logo_dark_url: logoUrl(r.logo_dark_url, short),
    font,
  };
}

/** `short` is lower case and a short name (OrgSignin checks it). Never retried: a failure shows the plain page. */
export const signinLookQuery = (short: string) =>
  queryOptions({
    queryKey: ["signin-look", short] as const,
    queryFn: async ({ signal }) => cleanLook(await api.get<unknown>(`/o/${short}/look.json`, undefined, signal), short),
    retry: false,
    staleTime: 60_000,
  });

/**
 * Remembers the branded sign-in page a person signed in at (`signin` in the first-paint cache), so sign-out and an
 * expired session go back there; null (a sign-in at /login) forgets it. The cache's look is left as it is:
 * applyBranding writes it once /auth/me answers, and keeps `signin`.
 */
export function rememberSignin(short: string | null): void {
  if (short !== null && !SHORT_NAME.test(short)) return;
  try {
    let cache: Record<string, unknown> | null = null;
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(BRAND_CACHE_KEY) || "null");
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) cache = parsed as Record<string, unknown>;
    } catch {
      /* broken: start again */
    }
    if (short !== null) {
      localStorage.setItem(BRAND_CACHE_KEY, JSON.stringify({ ...(cache ?? { v: 2, tenantId: null, look: null }), signin: short }));
      return;
    }
    if (!cache || !Object.hasOwn(cache, "signin")) return;
    const { signin: _, ...rest } = cache;
    if (rest.v === 2 && !rest.look) localStorage.removeItem(BRAND_CACHE_KEY);
    else localStorage.setItem(BRAND_CACHE_KEY, JSON.stringify(rest));
  } catch {
    /* private mode */
  }
}

export interface SigninValue {
  /** The organisation's short name, lower case; null on Keevah's own pages. */
  short: string | null;
  /** null on Keevah's own pages, and while look.json hasn't answered (or failed). */
  look: SigninLook | null;
  /** Where the sign-in pages link to each other. */
  paths: { signIn: string; forgot: string };
}

/** Keevah's own sign-in pages (/login, /forgot-password, /set-password), unless OrgSignin provides one. */
export const SigninContext = createContext<SigninValue>({
  short: null,
  look: null,
  paths: { signIn: "/login", forgot: "/forgot-password" },
});

export const useSignin = () => useContext(SigninContext);
