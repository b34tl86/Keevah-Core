import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** One signed-in device. `id` is a one-way digest, only good for keying rows. */
export interface DeviceSession {
  id: string;
  created_at: string;
  last_used_at: string;
  current: boolean;
}

export const accountKeys = {
  sessions: ["account", "sessions"] as const,
};

export const sessionsQuery = () =>
  queryOptions({
    queryKey: accountKeys.sessions,
    queryFn: ({ signal }) => api.get<DeviceSession[]>("/auth/sessions", undefined, signal),
  });

export const accountApi = {
  /** Needs the current password. Other devices are signed out; this one gets a fresh session. */
  changePassword: (body: { current_password: string; new_password: string }) =>
    api.post<{ message: string }>("/auth/password", body),
  signOutOtherDevices: () => api.post<{ ended: number }>("/auth/sessions/revoke-others"),
};
