import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { SecondStepMethod, TwoStepSetup } from "@/features/account/api";

/** POST /auth/login: signed in, or the password was right and a second step is needed first. */
export type LoginResult =
  | { status: "signed_in"; redirect: string }
  | { status: "two_step_required"; methods: SecondStepMethod[] }
  | { status: "two_step_setup_required" };

export const signInOptionsQuery = () =>
  queryOptions({
    queryKey: ["auth", "options"] as const,
    // invites: the email server and the public address are both set, so the user dialog can offer them.
    queryFn: ({ signal }) =>
      api.get<{ password_reset: boolean; invites?: boolean }>("/auth/options", undefined, signal),
    staleTime: 5 * 60_000,
  });

export const signInApi = {
  login: (body: { email: string; password: string }) => api.post<LoginResult>("/auth/login", body),
  /** 401: wrong code (try again). 410: the sign-in timed out or ran out of tries: start again with the password. */
  verify: (body: { code: string; method: SecondStepMethod }) =>
    api.post<{ status: "signed_in"; recovery_codes_remaining: number | null }>("/auth/login/verify", body),
  startRequiredSetup: () => api.post<TwoStepSetup>("/auth/login/enrol/start"),
  confirmRequiredSetup: (code: string) =>
    api.post<{ status: "signed_in"; recovery_codes: string[] }>("/auth/login/enrol/confirm", { code }),
  /** Always the same answer whether or not the address has an account. 503: no email server is set up. */
  requestPasswordReset: (email: string) => api.post<{ message: string }>("/auth/password-reset/request", { email }),
  confirmPasswordReset: (body: { email: string; code: string; new_password: string }) =>
    api.post<{ message: string }>("/auth/password-reset/confirm", body),
  /**
   * The Set your password page. 204: done, sign in. 400: the link has expired or was used (every unusable link
   * gets that answer). 422: the password doesn't meet the rules, and the link still works.
   */
  acceptInvite: (body: { token: string; password: string }) => api.post<void>("/auth/invite/accept", body),
};
