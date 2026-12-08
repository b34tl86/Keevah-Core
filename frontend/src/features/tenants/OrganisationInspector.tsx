import { useMutation, useQuery } from "@tanstack/react-query";
import { useIsMobile } from "@/hooks/use-mobile";
import {
  ActivityIcon,
  BotIcon,
  Building2Icon,
  CheckCircle2Icon,
  ClockIcon,
  ExternalLinkIcon,
  NetworkIcon,
  RefreshCwIcon,
  ServerIcon,
  ShieldAlertIcon,
  XCircleIcon,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ActiveBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import type { Tenant } from "@/types/api";
import { tenantApi, tenantQuery } from "./api";
import { DangerZone } from "./DangerZone";

type InspectorTab = "overview" | "pbx" | "receptionist" | "departments" | "danger";

interface OrganisationInspectorProps {
  tenantId: number;
  initialTenant?: Tenant;
}

export function OrganisationInspector({ tenantId, initialTenant }: OrganisationInspectorProps) {
  const isMobile = useIsMobile();
  const { data: tenant, isPending, isError } = useQuery({
    ...tenantQuery(tenantId),
    initialData: initialTenant,
  });
  const [activeTab, setActiveTab] = useState<InspectorTab>("overview");

  const testPbx = useMutation({
    mutationFn: () => tenantApi.testPbx(tenantId),
  });

  if (isPending) {
    return (
      <Card className="p-6 space-y-4">
        <div className="flex items-center gap-4">
          <Skeleton className="h-12 w-12 rounded-lg" />
          <div className="space-y-2">
            <Skeleton className="h-6 w-48" />
            <Skeleton className="h-4 w-32" />
          </div>
        </div>
        <Skeleton className="h-48 w-full rounded-lg" />
      </Card>
    );
  }

  if (isError || !tenant) {
    return (
      <Card className="p-6 text-center text-muted-foreground">
        <Building2Icon className="mx-auto mb-2 h-8 w-8 opacity-40" />
        <p className="font-medium text-foreground">Could not load organisation details</p>
        <p className="text-sm">Select an organisation from the fleet list on the left.</p>
      </Card>
    );
  }

  const deptEntries = Object.entries(tenant.department_extensions ?? {});
  const monogram = tenant.name
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <div className="space-y-6">
      {/* Command Center Header Card */}
      <Card className="p-5 overflow-hidden border-l-4 border-l-[var(--wayfinding)]">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3.5 min-w-0">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg bg-[var(--sign-panel)] text-lg font-bold text-[var(--wayfinding)] border border-[var(--sign-panel-border)] shadow-sm">
              {monogram}
            </div>
            <div className="min-w-0 space-y-0.5">
              <div className="flex items-center gap-2 flex-wrap">
                <h2
                  {...(isMobile ? { tabIndex: -1, "data-inspector-heading": "" } : {})}
                  className={isMobile ? "outline-none text-xl font-bold tracking-tight truncate text-foreground" : "text-xl font-bold tracking-tight truncate text-foreground"}
                >{tenant.name}</h2>
                <ActiveBadge active={tenant.is_active} />
              </div>
              <p className="text-xs font-mono text-muted-foreground truncate">
                {tenant.subdomain}.keevah.internal
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Button variant="outline" size="sm" asChild>
              <Link to={`/organisations/${tenant.id}`} className="gap-1.5">
                <ActivityIcon className="h-3.5 w-3.5 text-muted-foreground" />
                Org Dashboard
              </Link>
            </Button>
            <Button size="sm" asChild>
              <Link to={`/settings/receptionist?tenant_id=${tenant.id}`} className="gap-1.5">
                <ExternalLinkIcon className="h-3.5 w-3.5" />
                Configure Settings
              </Link>
            </Button>
          </div>
        </div>

        {/* Tab Navigation */}
        <div className="mt-5 flex border-b border-border overflow-x-auto gap-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setActiveTab("overview")}
            className={`flex items-center gap-1.5 px-3 py-2 border-b-2 transition-colors whitespace-nowrap ${
              activeTab === "overview"
                ? "border-[var(--wayfinding)] text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <Building2Icon className="h-3.5 w-3.5" />
            Overview
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("pbx")}
            className={`flex items-center gap-1.5 px-3 py-2 border-b-2 transition-colors whitespace-nowrap ${
              activeTab === "pbx"
                ? "border-[var(--wayfinding)] text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <ServerIcon className="h-3.5 w-3.5" />
            PBX & Telephony
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("receptionist")}
            className={`flex items-center gap-1.5 px-3 py-2 border-b-2 transition-colors whitespace-nowrap ${
              activeTab === "receptionist"
                ? "border-[var(--wayfinding)] text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <BotIcon className="h-3.5 w-3.5" />
            AI Receptionist
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("departments")}
            className={`flex items-center gap-1.5 px-3 py-2 border-b-2 transition-colors whitespace-nowrap ${
              activeTab === "departments"
                ? "border-[var(--wayfinding)] text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <NetworkIcon className="h-3.5 w-3.5" />
            Departments ({deptEntries.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("danger")}
            className={`flex items-center gap-1.5 px-3 py-2 border-b-2 transition-colors whitespace-nowrap ${
              activeTab === "danger"
                ? "border-destructive text-destructive"
                : "border-transparent text-muted-foreground hover:text-destructive"
            }`}
          >
            <ShieldAlertIcon className="h-3.5 w-3.5" />
            Danger Zone
          </button>
        </div>
      </Card>

      {/* Tab 1: Overview */}
      {activeTab === "overview" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Card className="p-4 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
              <ServerIcon className="h-4 w-4 text-[var(--wayfinding)]" />
              PBX Telephony Endpoint
            </div>
            <p className="text-base font-mono font-semibold text-foreground">
              {tenant.pbx_host}:{tenant.pbx_port}
            </p>
            <p className="text-xs text-muted-foreground">
              AMI user: <span className="font-mono">{tenant.ami_username || "standard"}</span>
            </p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
              <BotIcon className="h-4 w-4 text-[var(--wayfinding)]" />
              AI Receptionist Persona
            </div>
            <p className="text-base font-semibold text-foreground">
              Voice: {tenant.ai_voice || "Aoede (UK English)"}
            </p>
            <p className="text-xs text-muted-foreground truncate">
              Fallback extension: <span className="font-mono">{tenant.ai_fallback_extension || "100"}</span>
            </p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
              <NetworkIcon className="h-4 w-4 text-[var(--wayfinding)]" />
              Department Routing
            </div>
            <p className="text-base font-semibold text-foreground">
              {deptEntries.length} {deptEntries.length === 1 ? "Department" : "Departments"} Configured
            </p>
            <p className="text-xs text-muted-foreground">
              Warm transfers enabled for designated colleagues
            </p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
              <ClockIcon className="h-4 w-4 text-[var(--wayfinding)]" />
              Operating Hours & Region
            </div>
            <p className="text-base font-semibold text-foreground">
              {tenant.time_zone || "Asia/Dubai (GST +04:00)"}
            </p>
            <p className="text-xs text-muted-foreground">
              Sunday–Thursday business schedule
            </p>
          </Card>
        </div>
      )}

      {/* Tab 2: PBX & Telephony Connection */}
      {activeTab === "pbx" && (
        <Card className="p-5 space-y-5">
          <div className="flex items-center justify-between pb-3 border-b">
            <div>
              <h3 className="font-bold text-base text-foreground">PBX & Asterisk AMI Endpoint</h3>
              <p className="text-xs text-muted-foreground">
                Connection parameters used by Asterisk bridge and Keevah Telephony daemon.
              </p>
            </div>
            <Button
              variant="outline"
              size="sm"
              disabled={testPbx.isPending}
              onClick={() => testPbx.mutate()}
              className="gap-1.5"
            >
              {testPbx.isPending ? (
                <Spinner className="h-3.5 w-3.5" />
              ) : (
                <RefreshCwIcon className="h-3.5 w-3.5" />
              )}
              Test PBX Handshake
            </Button>
          </div>

          {testPbx.data && (
            <div
              className={`flex items-center gap-2 p-3 rounded-md text-xs font-medium border ${
                testPbx.data.ok
                  ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                  : "bg-destructive/10 border-destructive/30 text-destructive"
              }`}
            >
              {testPbx.data.ok ? (
                <CheckCircle2Icon className="h-4 w-4 shrink-0" />
              ) : (
                <XCircleIcon className="h-4 w-4 shrink-0" />
              )}
              <span>{testPbx.data.detail}</span>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">PBX Host Address</label>
              <div className="p-2 rounded bg-muted/50 font-mono text-sm">{tenant.pbx_host}</div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">SIP / AMI Port</label>
              <div className="p-2 rounded bg-muted/50 font-mono text-sm">{tenant.pbx_port}</div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">AMI Username</label>
              <div className="p-2 rounded bg-muted/50 font-mono text-sm">{tenant.ami_username || "receptionist"}</div>
            </div>
          </div>

          <div className="pt-2">
            <Button variant="secondary" size="sm" asChild>
              <Link to={`/settings/phone-system?tenant_id=${tenant.id}#pbx`} className="gap-1">
                Edit PBX credentials & connection details →
              </Link>
            </Button>
          </div>
        </Card>
      )}

      {/* Tab 3: AI Receptionist */}
      {activeTab === "receptionist" && (
        <Card className="p-5 space-y-4">
          <div className="pb-3 border-b">
            <h3 className="font-bold text-base text-foreground">Google Gemini Live Voice & Persona</h3>
            <p className="text-xs text-muted-foreground">
              Real-time conversational voice synthesis and greeting persona for callers.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Selected Voice Profile</label>
              <div className="p-2 rounded bg-muted/50 font-semibold text-sm">
                {tenant.ai_voice || "Aoede (UK Professional)"}
              </div>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Fallback Extension</label>
              <div className="p-2 rounded bg-muted/50 font-mono text-sm">
                {tenant.ai_fallback_extension || "100"}
              </div>
            </div>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">AI Persona System Prompt</label>
            <div className="p-3 rounded bg-muted/50 text-xs font-mono leading-relaxed whitespace-pre-wrap max-h-48 overflow-y-auto border">
              {tenant.ai_persona_prompt || "You are the receptionist. Greet callers warmly and route their inquiries."}
            </div>
          </div>

          <div className="pt-2">
            <Button variant="secondary" size="sm" asChild>
              <Link to={`/settings/receptionist?tenant_id=${tenant.id}`} className="gap-1">
                Customize voice & prompt in full settings →
              </Link>
            </Button>
          </div>
        </Card>
      )}

      {/* Tab 4: Departments */}
      {activeTab === "departments" && (
        <Card className="p-5 space-y-4">
          <div className="pb-3 border-b flex items-center justify-between">
            <div>
              <h3 className="font-bold text-base text-foreground">Department Extensions & Transfers</h3>
              <p className="text-xs text-muted-foreground">
                Extensions dialed when callers ask for specific departments or teams.
              </p>
            </div>
            <Button variant="secondary" size="sm" asChild>
              <Link to={`/settings/departments?tenant_id=${tenant.id}`}>
                Edit Routing
              </Link>
            </Button>
          </div>

          {deptEntries.length === 0 ? (
            <p className="text-sm text-muted-foreground py-4 text-center">
              No departments configured yet. Add them in reception settings.
            </p>
          ) : (
            <div className="grid gap-2.5 sm:grid-cols-2">
              {deptEntries.map(([name, ext]) => (
                <div
                  key={name}
                  className="flex items-center justify-between p-2.5 rounded-md border bg-muted/30"
                >
                  <span className="text-sm font-semibold text-foreground capitalize">
                    {name.replace(/_/g, " ")}
                  </span>
                  <span className="font-mono text-xs px-2 py-0.5 rounded bg-primary/10 text-primary font-medium">
                    Ext {ext}
                  </span>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Tab 5: Danger Zone */}
      {activeTab === "danger" && <DangerZone tenant={tenant} />}
    </div>
  );
}
