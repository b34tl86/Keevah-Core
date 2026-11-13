// One page of an organisation's settings (pages.ts). Admins edit their own organisation; super admins pick one with
// ?tenant_id= (from Organisations). /settings/reception, the old single page, sends each link to the page it means.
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
import { SETTINGS } from "@/features/settings-search";
import { ForbiddenPage } from "@/features/errors/ErrorPages";
import { canOpenFormPage, FORM_PAGES, pageOfSection, type FormPage } from "./pages";
import { SettingsForm } from "./SettingsForm";
import { PAGE_COLUMN } from "@/components/common/layout";

/** "7" -> 7. Anything else (missing, "0", "-1", "7a", "1e3") -> null. */
export function SettingsPage({ page }: { page: FormPage }) {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);

  // Nothing on this page they can change: the page isn't theirs (the menu doesn't offer it either).
  if (!canOpenFormPage(user, page.id)) return <ForbiddenPage />;

  if (isSuper && tenantId === null) {
    if (params.has("tenant_id")) return <Navigate to="/settings/organisations" replace />;
    return <SuperAdminDefaultSettings page={page} />;
  }
  if (tenantId === null) return <TenantUnavailable isSuper={false} title={page.label} />;
  return <TenantSettings key={tenantId} tenantId={tenantId} isSuper={isSuper} page={page} />;
}

function SuperAdminDefaultSettings({ page }: { page: FormPage }) {
  const tenants = useQuery(tenantsQuery());
  // Keeps a link's #field, so it opens once the organisation is picked.
  const { hash } = useLocation();

  if (tenants.isPending) return <SettingsSkeleton title={page.label} />;
  if (tenants.isError) {
    return <LoadError title={page.label} error={tenants.error} onRetry={() => void tenants.refetch()} />;
  }
  const first = tenants.data?.[0];
  if (!first) {
    return <Navigate to="/settings/organisations" replace />;
  }
  return <Navigate to={`${page.path}?tenant_id=${first.id}${hash}`} replace />;
}

function TenantSettings({ tenantId, isSuper, page }: { tenantId: number; isSuper: boolean; page: FormPage }) {
  const tenant = useQuery(tenantQuery(tenantId));

  // Keep showing the form if a background refetch fails; only a first load can error out.
  if (tenant.data) return <SettingsForm key={tenant.data.id} tenant={tenant.data} page={page} />;
  if (tenant.isPending) return <SettingsSkeleton title={page.label} />;
  if (isStatus(tenant.error, 404) || isStatus(tenant.error, 403)) {
    return <TenantUnavailable isSuper={isSuper} title={page.label} />;
  }
  return <LoadError title={page.label} error={tenant.error} onRetry={() => void tenant.refetch()} />;
}

function LoadError({ title, error, onRetry }: { title: string; error: unknown; onRetry: () => void }) {
  useDocumentTitle(title);
  return <ErrorState error={error} title="Couldn't load these settings" onRetry={onRetry} className="min-h-[50vh]" />;
}

/** 404/403: the organisation is gone or out of scope. Offer the way back. */
function TenantUnavailable({ isSuper, title }: { isSuper: boolean; title: string }) {
  useDocumentTitle(title);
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

function SettingsSkeleton({ title }: { title: string }) {
  useDocumentTitle(title);
  return (
    <div className="space-y-6" aria-busy="true">
      <span className="sr-only" role="status">
        Loading settings…
      </span>
      <div className="space-y-2" aria-hidden="true">
        <Skeleton className="h-8 w-56 max-w-full" />
        <Skeleton className="h-4 w-80 max-w-full" />
      </div>
      <div aria-hidden="true">
        <div className={`${PAGE_COLUMN} space-y-6`}>
          {[3, 2].map((rows, i) => (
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

/**
 * /settings/reception, the old single page: a link to one of its sections or fields ("#pbx" from the setup checklist,
 * "#call-ring_seconds" from a bookmark) goes to the page that has it now. Anything else opens Voice and greeting.
 */
export function ReceptionRedirect() {
  const { search, hash } = useLocation();
  const id = decodeURIComponent(hash.slice(1));
  const page =
    pageOfSection(id) ??
    Object.values(FORM_PAGES).find((p) => SETTINGS.some((s) => s.id === id && s.path === p.path)) ??
    FORM_PAGES.receptionist;
  return <Navigate to={`${page.path}${search}${hash}`} replace />;
}
