// Accounts: every login on the platform (operators only). An organisation's people are on its Members page.
import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Account, AccountUpdate, OperatorCreate } from "@/types/api";

export const userKeys = {
  all: ["users"] as const,
  list: () => ["users", "list"] as const,
};

export const accountsQuery = () =>
  queryOptions({
    queryKey: userKeys.list(),
    queryFn: ({ signal }) => api.get<Account[]>("/api/users", undefined, signal),
  });

export const accountApi = {
  /** A new operator (super admin). */
  create: (body: OperatorCreate) => api.post<Account>("/api/users", body),
  update: (id: number, body: AccountUpdate) => api.put<Account>(`/api/users/${id}`, body),
  /** Switches the login off everywhere and signs it out. 409: it's the last owner of an organisation. */
  switchOff: (id: number) => api.delete(`/api/users/${id}`),
  switchOn: (id: number) => api.put<Account>(`/api/users/${id}`, { is_active: true }),
  /** Permanently deletes the account. 400: own account; 409: last owner of an organisation. */
  remove: (id: number) => api.delete(`/api/users/${id}/permanent`),
  /** Turns their two-step sign-in off (lost phone) and signs them out everywhere. */
  resetTwoStep: (id: number) => api.post<void>(`/api/users/${id}/two-step/reset`),
};
