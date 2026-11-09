// Finding a setting by what it's called or what it's for. Runs on the list in ./index, in the browser.
import { parseTenantId } from "@/lib/params";
import { can, type Capability } from "@/lib/capabilities";
import type { Me } from "@/types/api";

/** Who can open a setting: everyone, operators only, or people with a capability (every one of a list). */
export type Who = "everyone" | "operators" | Capability | readonly Capability[];

export function canOpen(who: Who, me: Me): boolean {
  if (who === "everyone") return true;
  if (who === "operators") return me.is_super_admin;
  return (typeof who === "string" ? [who] : who).every((cap) => can(me, cap));
}

export interface Setting {
  /** The words on the page, so the search and the page say the same thing. */
  label: string;
  /** Other words people use for it ("timezone", "business hours"). */
  words?: readonly string[];
  page: string;
  section?: string;
  path: string;
  /** The element to open at: a field, or a section when the field can be hidden. None for a whole page. */
  id?: string;
  /** Who can open it; the API refuses everyone else too. */
  who: Who;
  /** Carries ?tenant_id= for a super admin, as the Settings menu does. */
  scoped?: boolean;
}

export const MAX_RESULTS = 12;

/** Lower case without accents, so "Été" and "ete" are the same. */
export function normalise(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

const wordsOf = (text: string | undefined) => (text ? normalise(text).split(/[^\p{L}\p{N}]+/u).filter(Boolean) : []);

const everyStarts = (typed: string[], words: string[]) => typed.every((t) => words.some((w) => w.startsWith(t)));

/**
 * 0 = the label is it, 1 = the label starts with it, 2 = words of the label, 3 = with the section or page, 4 = with a
 * synonym. "Staff" is the Staff section before "Staff can dial outside numbers…", though that one comes first.
 */
function rank(setting: Setting, typed: string[]): number | null {
  const label = wordsOf(setting.label);
  if (label.join(" ") === typed.join(" ")) return 0;
  if (label.join(" ").startsWith(typed.join(" "))) return 1;
  if (everyStarts(typed, label)) return 2;
  const place = [...label, ...wordsOf(setting.section), ...wordsOf(setting.page)];
  if (everyStarts(typed, place)) return 3;
  if (everyStarts(typed, [...place, ...(setting.words ?? []).flatMap(wordsOf)])) return 4;
  return null;
}

/** The best matches this person can open, best first; ties keep the list's own (page) order. */
export function searchSettings(settings: readonly Setting[], query: string, me: Me): Setting[] {
  const typed = wordsOf(query);
  if (typed.length === 0) return [];
  return settings
    .filter((setting) => canOpen(setting.who, me))
    .map((setting, order) => ({ setting, order, rank: rank(setting, typed) }))
    .filter((hit): hit is { setting: Setting; order: number; rank: number } => hit.rank !== null)
    .sort((a, b) => a.rank - b.rank || a.order - b.order)
    .slice(0, MAX_RESULTS)
    .map((hit) => hit.setting);
}

/** "Departments › Fallback extension", or just "Call timing" for a page with one card. */
export function whereItLives(setting: Setting): string {
  // A page with one card shares its name ("Call timing"): say it once.
  return setting.section && setting.section !== setting.page ? `${setting.page} › ${setting.section}` : setting.page;
}

export function settingHref(setting: Setting, tenantId: number | null): string {
  const search = setting.scoped && tenantId !== null ? `?tenant_id=${tenantId}` : "";
  return `${setting.path}${search}${setting.id ? `#${setting.id}` : ""}`;
}

/** The organisation a super admin is looking at: ?tenant_id= on settings pages, or an organisation's dashboard. */
export function tenantInView(pathname: string, search: string): number | null {
  const fromPath = /^\/organisations\/([^/]+)/.exec(pathname)?.[1];
  return parseTenantId(fromPath ?? new URLSearchParams(search).get("tenant_id"));
}
