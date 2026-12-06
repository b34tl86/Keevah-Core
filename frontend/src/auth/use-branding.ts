// Which organisation's branding the shell wears (#22). A member: the active organisation's, from /auth/me. An
// operator never keeps an active organisation (auth.tsx followServer); they look at one on its pages (its dashboard,
// or settings with ?tenant_id=), so the shell asks /auth/me for that organisation, the way those pages name it on
// their own requests, and wears its branding there. The main /auth/me answer is left alone, so nothing else changes.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { useLocation } from "react-router";
import { api } from "@/lib/api";
import { applyBranding } from "@/theme/branding";
import type { Branding, Me } from "@/types/api";
import { useUser } from "./auth";

/** The organisation an operator is looking at: /organisations/:id, else ?tenant_id=, else none. */
export function operatorOrgId(pathname: string, search: string): number | null {
  const raw = /^\/organisations\/(\d+)/.exec(pathname)?.[1] ?? new URLSearchParams(search).get("tenant_id");
  const id = Number(raw);
  return Number.isInteger(id) && id > 0 ? id : null;
}

const operatorBrandQuery = (tenantId: number) =>
  queryOptions({
    queryKey: ["operator-brand", tenantId] as const,
    queryFn: ({ signal }) => api.get<Me>("/auth/me", { tenant_id: tenantId }, signal),
    staleTime: 60_000,
  });

export interface ShellBranding {
  branding: Branding | null;
  /** The organisation's name, for the logo's alt text. */
  name: string;
  /** The organisation the branding is for. */
  tenantId: number | null;
}

/** The branding the shell shows. Only call below <RequireAuth> and inside the router. */
export function useBranding(): ShellBranding {
  const user = useUser();
  const { pathname, search } = useLocation();
  const id = user.is_super_admin ? operatorOrgId(pathname, search) : null;
  const operator = useQuery({ ...operatorBrandQuery(id ?? 0), enabled: id !== null });
  if (!user.is_super_admin) {
    return { branding: user.active?.branding ?? null, name: user.active?.tenant_name ?? "", tenantId: user.active?.tenant_id ?? null };
  }
  const active = id === null ? null : operator.data?.active;
  if (!active || active.tenant_id !== id) return { branding: null, name: "", tenantId: id };
  return { branding: active.branding ?? null, name: active.tenant_name, tenantId: id };
}

/** For operators, applies the branding of the organisation in view, and removes it on platform pages. Members' is
 *  applied by AuthProvider as /auth/me answers, before the shell renders. */
export function useOperatorBranding() {
  const user = useUser();
  const { branding, tenantId } = useBranding();
  useEffect(() => {
    if (user.is_super_admin) applyBranding(branding, tenantId);
  }, [user.is_super_admin, branding, tenantId]);
}
