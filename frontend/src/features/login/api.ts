import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { SecondStepMethod, TwoStepSetup } from "@/features/account/api";

/** POST /auth/login: signed in, or the password was right and a second step is needed first. */
export type LoginResult =
  | { status: "signed_in"; redirect: string }
  | { status: "two_step_required"; methods: SecondStepMethod[] }
  | { status: "two_step_setup_required" };

export interface SignInOptions {
  password_reset: boolean;
  invites?: boolean;
  first_run?: boolean;
  /** The Welcome page must ask for the setup code the installer printed. */
  setup_code_required?: boolean;
}

/** POST /auth/first-run: the first super admin. 403: wrong setup code (on setup_code), or not on this computer. 409: done already. */
export interface FirstAdmin {
  setup_code: string;
  full_name: string;
  email: string;
  password: string;
}

/** POST /auth/invite/preview: who an invite is for, and whether they still need a password. Never spends the link. */
export interface InvitePreview {
  organisation: string;
  email: string;
  /** A new account: they choose a password. An existing one just joins. */
  needs_password: boolean;
}

export const signInOptionsQuery = () =>
  queryOptions({
    queryKey: ["auth", "options"] as const,
    // invites: the email server and the public address are both set, so the user dialog can offer them.
    // first_run: nobody can sign in yet; the Welcome page creates the first super admin.
    queryFn: ({ signal }) => api.get<SignInOptions>("/auth/options", undefined, signal),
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
  /** 400: the link has expired or was used (every unusable link gets that answer). */
  previewInvite: (token: string) => api.post<InvitePreview>("/auth/invite/preview", { token }),
  /**
   * Joins the invited account to the organisation. 204: done. 400: the link can't be used. 422: a new account's
   * password doesn't meet the rules, or an existing account sent one; the link still works.
   */
  acceptInvite: (body: { token: string; password?: string }) => api.post<void>("/auth/invite/accept", body),
  createFirstAdmin: (body: FirstAdmin) => api.post<{ email: string }>("/auth/first-run", body),
};
