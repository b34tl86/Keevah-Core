import { queryOptions, type QueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Me } from "@/types/api";

/** One signed-in device. `id` is a one-way digest, only good for keying rows and signing that device out. */
export interface DeviceSession {
  id: string;
  created_at: string;
  last_used_at: string;
  current: boolean;
  /** "Chrome on macOS"; null for sign-ins from before devices were recorded. */
  device: string | null;
  ip: string | null;
}

export interface TwoStepStatus {
  enabled: boolean;
  enrolled_at: string | null;
  recovery_codes_remaining: number;
  /** The sign-in policy requires it for this person's role, so it can't be turned off. */
  required: boolean;
}

/** A new authenticator secret; the otpauth:// link is what the QR code carries. */
export interface TwoStepSetup {
  secret: string;
  otpauth_uri: string;
}

export type SecondStepMethod = "totp" | "recovery_code";

/** One line of "Recent activity": already in plain words. */
export interface ActivityEntry {
  id: number;
  at: string;
  action: string;
  outcome: "success" | "failure" | "denied";
  summary: string;
  ip: string | null;
  device: string | null;
}

export const accountKeys = {
  sessions: ["account", "sessions"] as const,
  twoStep: ["account", "two-step"] as const,
  activity: ["account", "activity"] as const,
};

/**
 * After any change to how you sign in (password, email, two-step sign-in): other devices may have been
 * signed out and there's a new line of activity, so reload all three.
 */
export function invalidateAccountSecurity(queryClient: QueryClient) {
  for (const queryKey of [accountKeys.twoStep, accountKeys.sessions, accountKeys.activity]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export const sessionsQuery = () =>
  queryOptions({
    queryKey: accountKeys.sessions,
    queryFn: ({ signal }) => api.get<DeviceSession[]>("/auth/sessions", undefined, signal),
  });

export const twoStepQuery = () =>
  queryOptions({
    queryKey: accountKeys.twoStep,
    queryFn: ({ signal }) => api.get<TwoStepStatus>("/auth/two-step", undefined, signal),
  });

export const activityQuery = () =>
  queryOptions({
    queryKey: accountKeys.activity,
    queryFn: ({ signal }) => api.get<ActivityEntry[]>("/auth/activity", { limit: 20 }, signal),
  });

export const accountApi = {
  /** Name and phone. Returns the updated Me: put it in the ["me"] cache. */
  updateProfile: (body: { full_name?: string; phone?: string | null }) => api.put<Me>("/auth/profile", body),
  /** A super admin's own time zone, for views across every organisation. Returns the updated Me. */
  updateTimeZone: (time_zone: string) => api.put<Me>("/auth/profile", { time_zone }),
  /** Your own extension in one organisation, which Take call rings; null clears it. Returns the updated Me. */
  updateExtension: (tenantId: number, extension: string | null) =>
    api.put<Me>(`/auth/organisations/${tenantId}/extension`, { extension }),
  /** "code_sent": confirm with the code emailed to the new address. "changed": done (no email server is set up). */
  requestEmailChange: (body: { new_email: string; current_password: string }) =>
    api.post<{ status: "code_sent" | "changed" }>("/auth/email/request", body),
  confirmEmailChange: (code: string) => api.post<Me>("/auth/email/confirm", { code }),
  /** Needs the current password. Other devices are signed out; this one gets a fresh session. */
  changePassword: (body: { current_password: string; new_password: string }) =>
    api.post<{ message: string }>("/auth/password", body),
  signOutOtherDevices: () => api.post<{ ended: number }>("/auth/sessions/revoke-others"),
  signOutDevice: (id: string) => api.delete<{ ended: number }>(`/auth/sessions/${id}`),
  startTwoStepSetup: (current_password: string) => api.post<TwoStepSetup>("/auth/two-step/setup", { current_password }),
  /** Confirms the set-up with a code from the app. Returns recovery codes, shown once. Other devices sign out. */
  enableTwoStep: (code: string) => api.post<{ recovery_codes: string[] }>("/auth/two-step/enable", { code }),
  disableTwoStep: (body: { current_password: string; code: string; method: SecondStepMethod }) =>
    api.post<TwoStepStatus>("/auth/two-step/disable", body),
  newRecoveryCodes: (body: { current_password: string; code: string; method: SecondStepMethod }) =>
    api.post<{ recovery_codes: string[] }>("/auth/two-step/recovery-codes", body),
};
