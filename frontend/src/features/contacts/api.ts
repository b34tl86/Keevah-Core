import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { CallerSettings, Contact, ContactInput } from "@/types/api";

export const contactKeys = {
  all: ["contacts"] as const,
  list: (tenantId: number) => ["contacts", "list", tenantId] as const,
  callerSettings: (tenantId: number) => ["contacts", "caller-settings", tenantId] as const,
};

/** Owners and admins (and super admins). Sorted by name by the API. */
export const contactsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: contactKeys.list(tenantId),
    queryFn: ({ signal }) => api.get<Contact[]>(`/api/tenants/${tenantId}/contacts`, undefined, signal),
  });

/** Returning callers: whether Keeva recognises them, how far back, and whether callers are saved as contacts. */
export const callerSettingsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: contactKeys.callerSettings(tenantId),
    queryFn: ({ signal }) => api.get<CallerSettings>(`/api/tenants/${tenantId}/caller-settings`, undefined, signal),
  });

/**
 * 422 on "name" or "number" in the API's own words (a clash with another contact included); 409 at the limit of
 * 1,000; 404 for a contact that has gone.
 */
export const contactApi = {
  create: (tenantId: number, body: ContactInput) => api.post<Contact>(`/api/tenants/${tenantId}/contacts`, body),
  update: (tenantId: number, id: number, body: ContactInput) =>
    api.put<Contact>(`/api/tenants/${tenantId}/contacts/${id}`, body),
  remove: (tenantId: number, id: number) => api.delete(`/api/tenants/${tenantId}/contacts/${id}`),
  /** Use a later caller's name (accept) or keep the contact's; 409 when there's no suggestion any more. */
  answerSuggestion: (tenantId: number, id: number, accept: boolean) =>
    api.post<Contact>(`/api/tenants/${tenantId}/contacts/${id}/suggestion`, { accept }),
  /** Fold `otherId` into `id` (its numbers and counts); `otherId` is deleted. */
  merge: (tenantId: number, id: number, otherId: number) =>
    api.post<Contact>(`/api/tenants/${tenantId}/contacts/${id}/merge`, { other_id: otherId }),
  saveCallerSettings: (tenantId: number, body: CallerSettings) =>
    api.put<CallerSettings>(`/api/tenants/${tenantId}/caller-settings`, body),
};
