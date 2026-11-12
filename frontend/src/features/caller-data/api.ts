// Caller data requests (issue #37): find, export and erase one caller's data, and stop transcribing their calls.
// Every request is a POST (or PUT), so the caller's number never goes in a URL. callers.data_requests only.
import { api } from "@/lib/api";

/** One thing found about the caller: a call, a contact, a webhook delivery... */
export interface FoundItem {
  when: string | null;
  title: string;
  detail: string | null;
  tags: string[];
  link: string | null;
  /** Why Erase leaves it (the organisation's own list), for a person to remove by hand. */
  kept: string | null;
}

/** One place a caller's data can be. The page lists them as the API sends them, so a new one needs no change here. */
export interface FoundSource {
  key: string;
  label: string;
  count: number;
  kept: number;
  summary: string | null;
  items: FoundItem[];
}

export interface CallerFound {
  numbers: string[];
  on_call_now: boolean;
  opted_out: boolean;
  sources: FoundSource[];
}

export interface NameMatch {
  number: string;
  names: string[];
  calls: number;
  last_call: string | null;
}

export interface CallerSearch {
  caller: CallerFound | null;
  matches: NameMatch[] | null;
  opt_outs: number;
}

export interface EraseResult {
  request_id: string;
  erased: Record<string, number>;
  kept: Record<string, number>;
  opted_out: boolean;
}

export interface CallerExport {
  request_id: string;
  [key: string]: unknown;
}

const base = (tenantId: number) => `/api/tenants/${tenantId}/caller-data`;

/** 422 on "number" (not a phone number) or "name" (too short); 409 on erase while the caller is on a call. */
export const callerDataApi = {
  search: (tenantId: number, query: { number: string } | { name: string }) =>
    api.post<CallerSearch>(`${base(tenantId)}/search`, query),
  export: (tenantId: number, number: string) => api.post<CallerExport>(`${base(tenantId)}/export`, { number }),
  erase: (tenantId: number, body: { number: string; confirm: string; opt_out: boolean }) =>
    api.post<EraseResult>(`${base(tenantId)}/erase`, body),
  optOut: (tenantId: number, number: string, optedOut: boolean) =>
    api.put<CallerFound>(`${base(tenantId)}/opt-out`, { number, opted_out: optedOut }),
};

/** Seven digits or more: a phone number; anything else is searched as a name. */
export function looksLikeNumber(text: string): boolean {
  return (text.match(/\d/g) ?? []).length >= 7 && /^[\d\s+()\-.]+$/.test(text.trim());
}
