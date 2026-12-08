// /appointments: what Keevah booked on calls, upcoming first. Anyone with appointments.view; a super
// admin picks the organisation, as on the organisation settings pages.
import { useQuery } from "@tanstack/react-query";
import { CalendarCheckIcon } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Pagination } from "@/components/common/Pagination";
import { PhoneNumber } from "@/components/common/PhoneNumber";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Card, CardContent } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RowBody } from "@/components/common/RowBody";
import { useIsMobile } from "@/hooks/use-mobile";
import { tenantsQuery } from "@/features/tenants/api";
import { parseTenantId } from "@/lib/params";
import { pluralize } from "@/lib/format";
import {
  APPOINTMENTS_PAGE_SIZE,
  appointmentsQuery,
  type Appointment,
  type AppointmentFilters,
  type AppointmentWhen,
} from "./api";
import { formatWhen, STATUS_LABELS } from "./format";

const WHEN: Array<[AppointmentWhen, string]> = [
  ["upcoming", "Upcoming"],
  ["past", "Past"],
  ["all", "All"],
];
const isWhen = (v: string | null): v is AppointmentWhen => WHEN.some(([w]) => w === v);
const parsePage = (v: string | null) => (v && /^\d{1,6}$/.test(v) && Number(v) >= 1 ? Number(v) : 1);

export function AppointmentsPage() {
  const user = useUser();
  const isSuper = user.is_super_admin;
  const [params, setParams] = useSearchParams();
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : null;
  const when: AppointmentWhen = isWhen(params.get("when")) ? (params.get("when") as AppointmentWhen) : "upcoming";
  const page = parsePage(params.get("page"));
  const tenants = useQuery({ ...tenantsQuery(), enabled: isSuper });

  // An operator starts on the first organisation.
  if (isSuper && tenantId === null) {
    if (tenants.data) {
      const first = tenants.data[0];
      if (first) return <Navigate to={`/appointments?tenant_id=${first.id}`} replace />;
      return (
        <div className="space-y-6">
          <PageHeader title="Appointments" />
          <EmptyState icon={CalendarCheckIcon} title="No organisations yet" />
        </div>
      );
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }

  const update = (next: { when?: AppointmentWhen; page?: number; tenant_id?: number }) => {
    const out = new URLSearchParams();
    const tenant = next.tenant_id ?? tenantId;
    if (isSuper && tenant !== null) out.set("tenant_id", String(tenant));
    const w = next.when ?? when;
    if (w !== "upcoming") out.set("when", w);
    const p = next.page ?? 1;
    if (p > 1) out.set("page", String(p));
    setParams(out, { preventScrollReset: true });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Appointments"
        description="Appointments callers booked, moved or cancelled with the receptionist. Times are in each appointment's own time zone."
      />
      <div className="flex flex-wrap items-end gap-3">
        {isSuper && (
          <OrganisationSelect
            value={tenantId}
            options={tenants.data ?? []}
            onChange={(id) => update({ tenant_id: id })}
          />
        )}
        <WhenTabs value={when} onChange={(w) => update({ when: w })} />
      </div>
      <AppointmentList
        filters={isSuper && tenantId !== null ? { tenant_id: tenantId, when } : { when }}
        page={page}
        onPage={(p) => update({ page: p })}
      />
    </div>
  );
}

function OrganisationSelect({
  value,
  options,
  onChange,
}: {
  value: number | null;
  options: Array<{ id: number; name: string }>;
  onChange: (id: number) => void;
}) {
  const id = useId();
  return (
    <div className="grid gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        Organisation
      </label>
      <NativeSelect id={id} value={value ?? ""} onChange={(e) => e.target.value && onChange(Number(e.target.value))} className="w-64">
        {options.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </NativeSelect>
    </div>
  );
}

/** Upcoming / Past / All, as a row of toggle buttons. */
function WhenTabs({ value, onChange }: { value: AppointmentWhen; onChange: (when: AppointmentWhen) => void }) {
  return (
    <div role="group" aria-label="Which appointments" className="inline-flex rounded-lg border bg-muted p-0.5">
      {WHEN.map(([w, label]) => (
        <button
          key={w}
          type="button"
          aria-pressed={value === w}
          onClick={() => onChange(w)}
          className={cn(
            "min-h-9 cursor-pointer rounded-md px-3 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
            value === w ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function AppointmentList({
  filters,
  page,
  onPage,
}: {
  filters: AppointmentFilters;
  page: number;
  onPage: (page: number) => void;
}) {
  const list = useQuery(appointmentsQuery(filters, page));
  const top = useRef<HTMLDivElement>(null);
  const settled = list.data && !list.isPlaceholderData ? list.data : undefined;
  const lastPage = settled ? Math.max(1, Math.ceil(settled.total / APPOINTMENTS_PAGE_SIZE)) : null;
  const outOfRange = lastPage !== null && page > lastPage;
  useEffect(() => {
    if (outOfRange && lastPage !== null) onPage(lastPage);
  }, [outOfRange, lastPage, onPage]);

  let announcement = "";
  if (list.isPending) announcement = "Loading appointments…";
  else if (settled) announcement = settled.total ? `${pluralize(settled.total, "appointment")} found` : "No appointments found";

  let body;
  if (list.isError) {
    body = <ErrorState error={list.error} title="Couldn't load appointments" onRetry={() => void list.refetch()} />;
  } else if (list.isPending || outOfRange) {
    body = (
      <div aria-hidden="true" className="space-y-3 p-(--card-spacing)">
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className="h-10" />
        ))}
      </div>
    );
  } else if (list.data.items.length === 0) {
    body = (
      <EmptyState
        icon={CalendarCheckIcon}
        title={filters.when === "upcoming" ? "No upcoming appointments" : "No appointments"}
        description="Appointments callers book with the receptionist are listed here."
      />
    );
  } else {
    body = <Rows items={list.data.items} busy={list.isPlaceholderData} />;
  }

  return (
    <div ref={top} className="scroll-mt-20">
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <Card className="gap-0 py-0">
        <CardContent className="px-0">{body}</CardContent>
        {list.data && list.data.total > 0 && !list.isError && !outOfRange && (
          <div className="border-t p-(--card-spacing)">
            <Pagination
              page={page}
              pageSize={APPOINTMENTS_PAGE_SIZE}
              total={list.data.total}
              onPageChange={(p) => {
                onPage(p);
                top.current?.scrollIntoView({ block: "start" });
              }}
            />
          </div>
        )}
      </Card>
    </div>
  );
}

function StatusBadge({ status }: { status: Appointment["status"] }) {
  return <ToneBadge tone={status === "booked" ? "success" : "neutral"}>{STATUS_LABELS[status] ?? status}</ToneBadge>;
}

function CallLink({ appointment }: { appointment: Appointment }) {
  if (appointment.call_id === null) return <span className="text-muted-foreground">—</span>;
  return <Link to={`/call-logs/${appointment.call_id}`}>View call</Link>;
}

function Rows({ items, busy }: { items: Appointment[]; busy: boolean }) {
  const isMobile = useIsMobile();
  return (
    <div aria-busy={busy || undefined} className={cn("transition-opacity", busy && "opacity-60")}>
      {isMobile ? (
        <ul aria-label="Appointments" className="divide-y divide-board-rule">
          {items.map((a) => {
            const when = formatWhen(a.start_at, a.time_zone);
            return (
              <li key={a.id}>
                <RowBody
                  to={a.call_id === null ? undefined : `/call-logs/${a.call_id}`}
                  label={a.call_id === null ? undefined : `View call, ${when}`}
                  primary={<span className="tabular-nums">{when}</span>}
                  secondary={a.type_name}
                  tertiary={
                    <>
                      {a.caller_name || "Unknown caller"}
                      {a.caller_number && (
                        <>
                          {" · "}
                          <PhoneNumber value={a.caller_number} />
                        </>
                      )}
                    </>
                  }
                  end={<StatusBadge status={a.status} />}
                />
              </li>
            );
          })}
        </ul>
      ) : (
      <Table aria-label="Appointments">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead scope="col" className="pl-(--card-spacing)">
              When
            </TableHead>
            <TableHead scope="col">Type</TableHead>
            <TableHead scope="col">Caller</TableHead>
            <TableHead scope="col">Number</TableHead>
            <TableHead scope="col">Status</TableHead>
            <TableHead scope="col" className="pr-(--card-spacing)">
              <span className="sr-only">Call</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="pl-(--card-spacing) whitespace-nowrap tabular-nums">{formatWhen(a.start_at, a.time_zone)}</TableCell>
              <TableCell className="max-w-56 truncate">{a.type_name}</TableCell>
              <TableCell className="max-w-56 truncate">{a.caller_name || "Unknown caller"}</TableCell>
              <TableCell className="whitespace-nowrap">
                {a.caller_number ? <PhoneNumber value={a.caller_number} /> : <span className="text-muted-foreground">—</span>}
              </TableCell>
              <TableCell>
                <StatusBadge status={a.status} />
              </TableCell>
              <TableCell className="pr-(--card-spacing) whitespace-nowrap">
                <CallLink appointment={a} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      )}
    </div>
  );
}
