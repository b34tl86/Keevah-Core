// Reception settings: how the AI receptionist answers one organisation's calls.
// Admins edit their own organisation; super admins pick one with ?tenant_id= (from Organisations).
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useLocation, useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { isSuper as isSuperRole } from "@/lib/roles";
import { SettingsForm } from "./SettingsForm";

const PAGE_TITLE = "Reception settings";

/** "7" -> 7. Anything else (missing, "0", "-1", "7a", "1e3") -> null. */
export function SettingsPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = isSuperRole(user.role);
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;

  if (isSuper && tenantId === null) {
    if (params.has("tenant_id")) return <Navigate to="/settings/organisations" replace />;
    return <SuperAdminDefaultSettings />;
  }
  if (tenantId === null) return <TenantUnavailable isSuper={false} />;
  return <TenantSettings key={tenantId} tenantId={tenantId} isSuper={isSuper} />;
}

function SuperAdminDefaultSettings() {
  const tenants = useQuery(tenantsQuery());
  // Keeps a link's #field, so it opens once the organisation is picked.
  const { hash } = useLocation();

  if (tenants.isPending) return <SettingsSkeleton />;
  if (tenants.isError) {
    return <LoadError error={tenants.error} onRetry={() => void tenants.refetch()} />;
  }
  const first = tenants.data?.[0];
  if (!first) {
    return <Navigate to="/settings/organisations" replace />;
  }
  return <Navigate to={`/settings/reception?tenant_id=${first.id}${hash}`} replace />;
}

function TenantSettings({ tenantId, isSuper }: { tenantId: number; isSuper: boolean }) {
  const tenant = useQuery(tenantQuery(tenantId));

  // Keep showing the form if a background refetch fails; only a first load can error out.
  if (tenant.data) return <SettingsForm key={tenant.data.id} tenant={tenant.data} isSuper={isSuper} />;
  if (tenant.isPending) return <SettingsSkeleton />;
  if (isStatus(tenant.error, 404) || isStatus(tenant.error, 403)) return <TenantUnavailable isSuper={isSuper} />;
  return <LoadError error={tenant.error} onRetry={() => void tenant.refetch()} />;
}

function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  useDocumentTitle(PAGE_TITLE);
  return <ErrorState error={error} title="Couldn't load these settings" onRetry={onRetry} className="min-h-[50vh]" />;
}

/** 404/403: the organisation is gone or out of scope. Offer the way back. */
function TenantUnavailable({ isSuper }: { isSuper: boolean }) {
  useDocumentTitle(PAGE_TITLE);
  return (
    <div className="flex min-h-[50vh] flex-col items-center justify-center gap-2 pb-12">
      <ErrorState
        title="Organisation not found"
        error={new Error("It may have been removed, or your account doesn't have access to it.")}
        className="flex-none pb-2"
      />
      <Button asChild variant="outline">
        {isSuper ? <Link to="/settings/organisations">Back to organisations</Link> : <Link to="/">Back to overview</Link>}
      </Button>
    </div>
  );
}

function SettingsSkeleton() {
  useDocumentTitle(PAGE_TITLE);
  return (
    <div className="space-y-6" aria-busy="true">
      <span className="sr-only" role="status">
        Loading settings…
      </span>
      <div className="space-y-2" aria-hidden="true">
        <Skeleton className="h-8 w-56 max-w-full" />
        <Skeleton className="h-4 w-80 max-w-full" />
      </div>
      <div className="lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-8" aria-hidden="true">
        <div className="hidden space-y-2 lg:block">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-7 w-32" />
          ))}
        </div>
        <div className="max-w-3xl min-w-0 space-y-6">
          {[3, 4, 2].map((rows, i) => (
            <Card key={i}>
              <CardHeader className="border-b">
                <Skeleton className="h-5 w-40" />
                <Skeleton className="h-4 w-72 max-w-full" />
              </CardHeader>
              <CardContent className="space-y-4">
                {Array.from({ length: rows }, (_, j) => (
                  <div key={j} className="space-y-2">
                    <Skeleton className="h-4 w-24" />
                    <Skeleton className="h-8 w-full" />
                  </div>
                ))}
              </CardContent>
            </Card>
          ))}
        </div>
      </div>
    </div>
  );
}
