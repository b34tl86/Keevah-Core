// Spam and robocall blocking (issue #35): an organisation's block and allow lists, what blocked callers get, and the
// platform's blocklist (super admins).
import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { BlockEntry, BlockedCallAction, BlockingSettings, CallBlocking } from "@/types/api";

export const blockingKeys = {
  all: ["call-blocking"] as const,
  organisation: (tenantId: number) => ["call-blocking", "organisation", tenantId] as const,
  platform: ["call-blocking", "platform"] as const,
};

/** calls.block: Owners, Admins, Managers and Receptionists (and super admins). */
export const callBlockingQuery = (tenantId: number) =>
  queryOptions({
    queryKey: blockingKeys.organisation(tenantId),
    queryFn: ({ signal }) => api.get<CallBlocking>(`/api/tenants/${tenantId}/call-blocking`, undefined, signal),
  });

/** Super admins only. */
export const platformBlockingQuery = () =>
  queryOptions({
    queryKey: blockingKeys.platform,
    queryFn: ({ signal }) => api.get<{ entries: BlockEntry[] }>("/api/system/call-blocking", undefined, signal),
  });

export interface EntryInput {
  number: string;
  list: "block" | "allow";
  kind: "number" | "prefix";
  note?: string;
}

export interface SettingsInput {
  action: BlockedCallAction;
  message: string | null;
  auto_block: boolean;
}

/**
 * 422 on "number" when it isn't a phone number; 409 on "number" when it's already listed, is a staff extension or a
 * contact, or is on the allow list; 409 at the limit; 404 for an entry that has gone.
 */
export const blockingApi = {
  add: (tenantId: number, body: EntryInput) => api.post<BlockEntry>(`/api/tenants/${tenantId}/call-blocking/entries`, body),
  remove: (tenantId: number, id: number) => api.delete(`/api/tenants/${tenantId}/call-blocking/entries/${id}`),
  /** settings.reception: Owners and Admins. */
  saveSettings: (tenantId: number, body: SettingsInput) =>
    api.put<BlockingSettings>(`/api/tenants/${tenantId}/call-blocking/settings`, body),
  /** Block this number: the call's caller goes on its organisation's blocklist. 409 when it already is, or has none. */
  blockCaller: (callId: number, tenantId: number) =>
    api.post<BlockEntry>(`/api/call-logs/${callId}/block`, {}, { tenant_id: tenantId }),
  addPlatform: (body: EntryInput) => api.post<BlockEntry>("/api/system/call-blocking/entries", body),
  removePlatform: (id: number) => api.delete(`/api/system/call-blocking/entries/${id}`),
};
