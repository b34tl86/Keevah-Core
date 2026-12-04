import { useUser } from "@/auth/auth";
import { useTenantZones } from "@/features/tenants/api";

/**
 * The zone to show a call list's times in. A super admin who filters to one organisation reads in that
 * organisation's zone, which is also the calendar the date filters use; otherwise undefined: the viewer's own.
 */
export function useCallLogZone(tenantId: number | undefined): string | undefined {
  const user = useUser();
  const zones = useTenantZones();
  return user.is_super_admin && tenantId !== undefined ? zones.get(tenantId) : undefined;
}
