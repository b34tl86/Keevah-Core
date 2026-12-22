import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { CallerSettings, Contact, ContactImportResult, ContactInput, NameSound } from "@/types/api";

export const contactKeys = {
  all: ["contacts"] as const,
  list: (tenantId: number) => ["contacts", "list", tenantId] as const,
  callerSettings: (tenantId: number) => ["contacts", "caller-settings", tenantId] as const,
  nameSounds: (tenantId: number) => ["contacts", "name-sounds", tenantId] as const,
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

/** How Keeva says names that aren't contacts. */
export const nameSoundsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: contactKeys.nameSounds(tenantId),
    queryFn: ({ signal }) => api.get<NameSound[]>(`/api/tenants/${tenantId}/name-sounds`, undefined, signal),
  });

/** The CSV download: a plain link, so the browser saves the file. */
export const exportUrl = (tenantId: number) => `/api/tenants/${tenantId}/contacts/export`;

/**
 * 422 on "name" or "number" in the API's own words (a clash with another contact included); 409 at the limit of
 * 1,000; 404 for a contact that has gone.
 */
export const contactApi = {
  /** Keep contacts permanently, or let them expire with the retention period again. */
  keep: (tenantId: number, ids: number[], kept: boolean) =>
    api.post<{ updated: number }>(`/api/tenants/${tenantId}/contacts/keep`, { ids, kept }),
  /** 422 on "file" when it isn't a usable CSV; 429 after 5 a minute. */
  importFile: (tenantId: number, file: File) =>
    api.upload<ContactImportResult>(`/api/tenants/${tenantId}/contacts/import`, file),
  create: (tenantId: number, body: ContactInput) => api.post<Contact>(`/api/tenants/${tenantId}/contacts`, body),
  update: (tenantId: number, id: number, body: ContactInput) =>
    api.put<Contact>(`/api/tenants/${tenantId}/contacts/${id}`, body),
  remove: (tenantId: number, id: number) => api.delete(`/api/tenants/${tenantId}/contacts/${id}`),
  /** Use a later caller's name or way of saying it (accept) or keep the contact's; 409 when there's no suggestion any more. */
  answerSuggestion: (tenantId: number, id: number, accept: boolean, field: "name" | "say_as" = "name") =>
    api.post<Contact>(`/api/tenants/${tenantId}/contacts/${id}/suggestion`, { accept, field }),
  /** The whole list; 422 on `items.<i>.name` or `items.<i>.say_as`. */
  saveNameSounds: (tenantId: number, items: NameSound[]) =>
    api.put<NameSound[]>(`/api/tenants/${tenantId}/name-sounds`, items),
  /** Fold `otherId` into `id` (its numbers and counts); `otherId` is deleted. */
  merge: (tenantId: number, id: number, otherId: number) =>
    api.post<Contact>(`/api/tenants/${tenantId}/contacts/${id}/merge`, { other_id: otherId }),
  saveCallerSettings: (tenantId: number, body: CallerSettings) =>
    api.put<CallerSettings>(`/api/tenants/${tenantId}/caller-settings`, body),
};
