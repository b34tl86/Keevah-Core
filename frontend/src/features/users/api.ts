import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { User, UserCreate, UserUpdate } from "@/types/api";

export const userKeys = {
  all: ["users"] as const,
  list: () => ["users", "list"] as const,
};

/** Admin+; the API scopes the list to the caller's organisation (all users for super admins). */
export const usersQuery = () =>
  queryOptions({
    queryKey: userKeys.list(),
    queryFn: ({ signal }) => api.get<User[]>("/api/users", undefined, signal),
  });

export const userApi = {
  create: (body: UserCreate) => api.post<User>("/api/users", body),
  update: (id: number, body: UserUpdate) => api.put<User>(`/api/users/${id}`, body),
  /** Deactivates (the backend never hard-deletes users) and signs them out everywhere. */
  deactivate: (id: number) => api.delete(`/api/users/${id}`),
  reactivate: (id: number) => api.put<User>(`/api/users/${id}`, { is_active: true }),
  /** Turns their two-step sign-in off (lost phone) and signs them out everywhere. */
  resetTwoStep: (id: number) => api.post<void>(`/api/users/${id}/two-step/reset`),
};
