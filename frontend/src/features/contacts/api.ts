import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Contact, ContactInput } from "@/types/api";

export const contactKeys = {
  all: ["contacts"] as const,
  list: (tenantId: number) => ["contacts", "list", tenantId] as const,
};

/** Owners and admins (and super admins). Sorted by name by the API. */
export const contactsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: contactKeys.list(tenantId),
    queryFn: ({ signal }) => api.get<Contact[]>(`/api/tenants/${tenantId}/contacts`, undefined, signal),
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
};
