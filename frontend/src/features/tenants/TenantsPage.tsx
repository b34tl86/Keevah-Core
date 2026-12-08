import { useQuery } from "@tanstack/react-query";
import { Building2Icon, PlusIcon, SearchXIcon } from "lucide-react";
import { useMemo, useRef, useState, type MouseEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { ActiveBadge, ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { PhoneListBar } from "@/components/common/PhoneFilters";
import { SortBar } from "@/components/common/SortBar";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { FilterSelect, SearchInput, SkeletonRows, SortableHead, TableSummary } from "@/features/users/table-parts";
import { useIsMobile } from "@/hooks/use-mobile";
import { useTableControls } from "@/hooks/use-table-controls";
import { formatDate, parseUtc } from "@/lib/format";
import { parseTenantId } from "@/lib/params";
import type { Tenant } from "@/types/api";
import { tenantsQuery } from "./api";
import { NewTenantDialog } from "./NewTenantDialog";
import { OrganisationInspector } from "./OrganisationInspector";
import { TenantRows } from "./TenantRows";

type StatusFilter = "any" | "active" | "inactive";
type SortKey = "name" | "created";

const STATUS_OPTIONS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: "any", label: "Any status" },
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
];

// Module-level so useTableControls' memo isn't invalidated every render.
const searchText = (t: Tenant) => `${t.name} ${t.subdomain} ${t.pbx_host}`;
const sorters: Record<SortKey, (t: Tenant) => string | number> = {
  name: (t) => t.name,
  created: (t) => parseUtc(t.created_at)?.getTime() ?? 0,
};

export function TenantsPage() {
  const tenants = useQuery(tenantsQuery());
  const isMobile = useIsMobile();
  const inspector = useRef<HTMLDivElement>(null);
  const [params, setParams] = useSearchParams();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("any");
  const filtered = useMemo(
    () => (tenants.data ?? []).filter((t) => statusFilter === "any" || t.is_active === (statusFilter === "active")),
    [tenants.data, statusFilter],
  );
  const table = useTableControls<Tenant, SortKey>({
    rows: filtered,
    searchText,
    sorters,
    initialSort: { key: "name", direction: "asc" },
  });
  const total = tenants.data?.length ?? 0;

  const paramTenantId = parseTenantId(params.get("tenant_id"));
  const activeTenantId = useMemo(() => {
    if (paramTenantId !== null && tenants.data?.some((t) => t.id === paramTenantId)) {
      return paramTenantId;
    }
    return table.visible[0]?.id ?? tenants.data?.[0]?.id ?? null;
  }, [paramTenantId, tenants.data, table.visible]);

  const selectTenant = (id: number) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tenant_id", String(id));
        return next;
      },
      { replace: true },
    );
  };

  // On a phone the inspector sits below the list: "Show details" brings it into view.
  const showDetails = (id: number) => {
    selectTenant(id);
    inspector.current?.scrollIntoView?.({ block: "start" });
    // The menu hands focus over (dialog: true), so it is not pulled back to the row: the heading takes it.
    setTimeout(() => inspector.current?.querySelector<HTMLElement>("[data-inspector-heading]")?.focus({ preventScroll: true }), 0);
  };

  const [open, setOpen] = useState(false);
  const returnFocus = useRef<HTMLElement | null>(null);
  const newButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const openCreate = (event: MouseEvent<HTMLElement>) => {
    returnFocus.current = event.currentTarget;
    setOpen(true);
  };
  // The dialog has no Radix trigger, so send focus back to whatever opened it. After a successful
  // create the page navigates away and the shell focuses <main> instead.
  const onDialogCloseAutoFocus = (event: Event) => {
    const target = returnFocus.current?.isConnected ? returnFocus.current : newButton.current;
    if (!target?.isConnected) return;
    event.preventDefault();
    target.focus();
  };

  const searching = table.query.trim() !== "";
  const filtering = statusFilter !== "any";
  const clearLabel = searching && filtering ? "Clear search and filters" : searching ? "Clear search" : "Clear filters";
  const clearFilters = () => {
    table.setQuery("");
    setStatusFilter("any");
    searchInput.current?.focus();
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Organisations"
        description="Each organisation is one customer PBX with its own receptionist and email notification settings."
        actions={
          <Button ref={newButton} className={isMobile ? "min-h-11" : undefined} onClick={openCreate}>
            <PlusIcon data-icon="inline-start" aria-hidden="true" />
            New organisation
          </Button>
        }
      />

      {tenants.isError ? (
        <Card className="gap-0 py-0">
          <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />
        </Card>
      ) : tenants.isSuccess && total === 0 ? (
        <Card className="gap-0 py-0">
          <EmptyState
            icon={Building2Icon}
            title="No organisations yet"
            description="Each customer gets its own organisation. Create one, then add its admin under Users."
            action={
              <Button onClick={openCreate}>
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                Create the first organisation
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="xl:grid xl:grid-cols-[28rem_minmax(0,1fr)] xl:gap-8 items-start">
          {/* Master Column: Fleet Directory */}
          <Card className="gap-0 py-0 overflow-hidden shadow-sm">
            {isMobile ? (
              <div className="flex flex-col gap-2 border-b p-(--card-spacing)">
                <PhoneListBar
                  search={
                    <div className="min-w-0 flex-1">
                      <SearchInput
                        label="Search organisations"
                        placeholder="Search by name, subdomain or PBX host"
                        value={table.query}
                        onChange={table.setQuery}
                        inputRef={searchInput}
                      />
                    </div>
                  }
                  chips={statusFilter === "any" ? [] : [{ key: "status", label: "Status", value: statusFilter === "active" ? "Active" : "Deactivated" }]}
                  onRemove={() => setStatusFilter("any")}
                  onClearAll={() => setStatusFilter("any")}
                  title="Filter organisations"
                  doneLabel="Show organisations"
                >
                  <FilterSelect label="Filter by status" value={statusFilter} onChange={setStatusFilter} options={STATUS_OPTIONS} />
                </PhoneListBar>
                <SortBar
                  controls={table}
                  columns={[
                    ["name", "Organisation"],
                    ["created", "Created"],
                  ]}
                />
              </div>
            ) : (
              <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:items-center">
                <SearchInput
                  label="Search organisations"
                  placeholder="Search by name, subdomain or PBX host"
                  value={table.query}
                  onChange={table.setQuery}
                  inputRef={searchInput}
                  className="sm:max-w-sm"
                />
                <FilterSelect label="Filter by status" value={statusFilter} onChange={setStatusFilter} options={STATUS_OPTIONS} />
              </div>
            )}

            {tenants.isPending ? (
              <>
                <p role="status" className="sr-only">
                  Loading organisations…
                </p>
                <SkeletonRows />
              </>
            ) : table.visible.length === 0 ? (
              <EmptyState
                icon={SearchXIcon}
                title="No organisations match"
                description={
                  searching
                    ? `Nothing matches “${table.query.trim()}”${filtering ? " with this filter" : ""}.`
                    : "Nothing matches this filter."
                }
                action={
                  <Button variant="outline" onClick={clearFilters}>
                    {clearLabel}
                  </Button>
                }
              />
            ) : isMobile ? (
              <TenantRows rows={table.visible} activeId={activeTenantId} onShow={showDetails} />
            ) : (
              <Table aria-label="Organisations">
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <SortableHead
                      sort={table.ariaSort("name")}
                      onSort={() => table.toggleSort("name")}
                      className="pl-(--card-spacing)"
                    >
                      Organisation
                    </SortableHead>
                    <TableHead scope="col" className="hidden md:table-cell">
                      PBX
                    </TableHead>
                    <TableHead scope="col" className="hidden text-right sm:table-cell">
                      Departments
                    </TableHead>
                    <TableHead scope="col">Status</TableHead>
                    <SortableHead
                      sort={table.ariaSort("created")}
                      onSort={() => table.toggleSort("created")}
                      className="hidden sm:table-cell"
                    >
                      Created
                    </SortableHead>
                    <TableHead scope="col" className="pr-(--card-spacing)">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {table.visible.map((tenant) => {
                    const isSelected = tenant.id === activeTenantId;
                    return (
                      <TableRow
                        key={tenant.id}
                        className={`cursor-pointer transition-colors ${
                          isSelected ? "bg-muted/80 shadow-[inset_3px_0_0_var(--wayfinding)] font-semibold" : ""
                        }`}
                        onClick={() => selectTenant(tenant.id)}
                      >
                        <TableCell className="pl-(--card-spacing)">
                          <Link
                            to={`/settings/receptionist?tenant_id=${tenant.id}`}
                            onClick={(e) => {
                              // On desktop split view, clicking sets active inspector without navigating away
                              if (window.innerWidth >= 1280) {
                                e.preventDefault();
                                selectTenant(tenant.id);
                              }
                            }}
                            className="font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:rounded"
                          >
                            {tenant.name}
                          </Link>
                          <div className="text-xs text-muted-foreground font-mono">{tenant.subdomain}</div>
                        </TableCell>
                        <TableCell className="hidden font-mono text-xs text-muted-foreground md:table-cell">
                          {tenant.pbx_host}:{tenant.pbx_port}
                        </TableCell>
                        <TableCell className="hidden text-right text-muted-foreground tabular-nums sm:table-cell">
                          {Object.keys(tenant.department_extensions ?? {}).length}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <ActiveBadge active={tenant.is_active} />
                            {/* No active Owner yet: invite or promote one (Members). */}
                            {tenant.needs_owner && <ToneBadge tone="warning">Needs an owner</ToneBadge>}
                          </div>
                        </TableCell>
                        <TableCell className="hidden text-muted-foreground tabular-nums sm:table-cell">
                          {formatDate(tenant.created_at)}
                        </TableCell>
                        <TableCell className="pr-(--card-spacing) text-right">
                          <Button variant="outline" size="sm" asChild>
                            <Link to={`/settings/receptionist?tenant_id=${tenant.id}`} aria-label={`Configure ${tenant.name}`}>
                              Configure
                            </Link>
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
            {tenants.isSuccess && (
              <TableSummary shown={table.visible.length} total={total} noun={["organisation", "organisations"]} />
            )}
          </Card>

          {/* Inspector Column: Configuration Command Hub */}
          <div ref={inspector} className={isMobile ? "mt-6 xl:mt-0 sticky top-6 scroll-mt-16" : "mt-6 xl:mt-0 sticky top-6"}>
            {activeTenantId ? (
              <OrganisationInspector
                tenantId={activeTenantId}
                initialTenant={tenants.data?.find((t) => t.id === activeTenantId)}
              />
            ) : (
              <Card className="p-8 text-center text-muted-foreground">
                <Building2Icon className="mx-auto mb-2 h-8 w-8 opacity-40" />
                <p className="font-medium text-foreground">Select an organisation</p>
                <p className="text-xs">Choose any client from the fleet directory to inspect or configure.</p>
              </Card>
            )}
          </div>
        </div>
      )}

      <NewTenantDialog open={open} onOpenChange={setOpen} onCloseAutoFocus={onDialogCloseAutoFocus} />
    </div>
  );
}
