import { useSearchParams } from "react-router";

/** A link to another organisation settings page that keeps a super admin on the organisation they picked. */
export function useSettingsHref(path: string): string {
  const [params] = useSearchParams();
  const tenantId = params.get("tenant_id");
  return tenantId ? `${path}?tenant_id=${tenantId}` : path;
}
