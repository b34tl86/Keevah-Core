// One place for every setting, grouped by the question someone opens Settings with: how calls are answered
// (Receptionist), where they go (Routing), what's sent and kept (Alerts and records), who and what connects (Access), the
// platform's (super admins) and your own account.
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { NativeSelect } from "@/components/ui/native-select";
import { boardQuery } from "@/features/board/api";
import { IdentityPlate } from "@/features/board/parts";
import { SettingsSearchBox } from "@/features/settings-search/SettingsSearch";
import { setupQuery } from "@/features/setup/api";
import { tenantsQuery } from "@/features/tenants/api";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { parseTenantId } from "@/lib/params";
import { ADMIN_ROLES, isSuper as isSuperRole } from "@/lib/roles";
import type { Role } from "@/types/api";

interface Item {
  path: string;
  label: string;
  /** Carries ?tenant_id= so a super admin stays on the organisation they picked. */
  scoped?: boolean;
  /** Only these roles see it (the API refuses everyone else too). */
  roles?: readonly Role[];
}

/** The first organisation page, where switching organisation lands from a page that isn't about one. */
const FIRST_ORGANISATION_PAGE = "/settings/receptionist";

const ORGANISATION_GROUPS: Array<{ label: string; items: Item[] }> = [
  { label: "Organisation", items: [{ path: "/settings/setup", label: "Setup", scoped: true, roles: ADMIN_ROLES }] },
  {
    label: "Receptionist",
    items: [
      { path: "/settings/receptionist", label: "Voice and greeting", scoped: true },
      { path: "/settings/ai-notice", label: "AI notice", scoped: true },
      { path: "/settings/knowledge", label: "Knowledge", scoped: true },
      { path: "/settings/hours", label: "Opening hours", scoped: true },
      { path: "/settings/call-timing", label: "Call timing", scoped: true },
    ],
  },
  {
    label: "Routing",
    items: [
      { path: "/settings/departments", label: "Departments", scoped: true },
      { path: "/settings/staff", label: "Staff directory", scoped: true },
      { path: "/settings/dial-out", label: "Dialling out", scoped: true },
      { path: "/settings/contacts", label: "Dial-out contacts", scoped: true, roles: ADMIN_ROLES },
    ],
  },
  {
    label: "Alerts and records",
    items: [
      { path: "/settings/email-summaries", label: "Email summaries", scoped: true },
      { path: "/settings/retention", label: "Data retention", scoped: true },
      { path: "/settings/usage", label: "Usage", scoped: true, roles: ADMIN_ROLES },
    ],
  },
  {
    label: "Access",
    items: [
      { path: "/settings/users", label: "Users", scoped: true },
      { path: "/settings/phone-system", label: "Phone system", scoped: true },
    ],
  },
];

/** The pages that are about one organisation, so switching organisation keeps you on them. */
const SCOPED_PATHS = ORGANISATION_GROUPS.flatMap((g) => g.items.map((i) => i.path));

function useGroups(isSuper: boolean, role: Role): Array<{ label: string; items: Item[] }> {
  const groups = [
    ...ORGANISATION_GROUPS,
    ...(isSuper
      ? [
          {
            label: "Platform",
            items: [
              { path: "/settings/organisations", label: "Organisations" },
              { path: "/settings/email", label: "Email server" },
              { path: "/settings/ai-models", label: "AI models" },
              { path: "/settings/platform-usage", label: "AI cost" },
              { path: "/settings/security", label: "Sign-in security" },
            ],
          },
        ]
      : []),
    { label: "You", items: [{ path: "/account", label: "My account" }] },
  ];
  return groups.map((g) => ({ ...g, items: g.items.filter((item: Item) => !item.roles || item.roles.includes(role)) }));
}

export function SettingsLayout() {
  const user = useUser();
  const isSuper = isSuperRole(user.role);
  const [params] = useSearchParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;
  const groups = useGroups(isSuper, user.role);
  const navId = useId();
  const href = (item: Item) => (item.scoped && isSuper && tenantId ? `${item.path}?tenant_id=${tenantId}` : item.path);
  // A link to a section or a field ("#pbx" from the setup checklist, "#call-ring_seconds" from the search) opens there,
  // on whichever settings page it is.
  useScrollToHash();

  return (
    <div className="lg:grid lg:grid-cols-[13.5rem_minmax(0,1fr)] lg:gap-10">
      <aside className="mb-6 lg:mb-0">
        {/* Taller than a short screen: it scrolls on its own, so the last groups stay reachable. */}
        <div className="space-y-5 lg:sticky lg:top-20 lg:-mr-2 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:pr-2 lg:pb-4">
          <SettingsSearchBox />
          {/* Phones: the same destinations as one menu. */}
          <div className="space-y-2 lg:hidden">
            {isSuper && <OrganisationPicker tenantId={tenantId} />}
            <label htmlFor="settings-jump" className="sr-only">
              Settings page
            </label>
            <NativeSelect id="settings-jump" value={pathname} onChange={(e) => {
              const item = groups.flatMap((g) => g.items).find((i) => i.path === e.target.value);
              if (item) void navigate(href(item));
            }}>
              {groups.map((group) => (
                <optgroup key={group.label} label={group.label}>
                  {group.items.map((item) => (
                    <option key={item.path} value={item.path}>
                      {item.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </NativeSelect>
          </div>
          <nav aria-label="Settings" className="hidden lg:block">
            {groups.map((group, index) => {
              // The group of the page you're on: its title carries the yellow marker too.
              const current = group.items.some((item) => item.path === pathname);
              const titleId = `${navId}-group-${index}`;
              return (
                // A labelled group, so a screen reader names the group as you move into its links.
                <div
                  key={group.label}
                  role="group"
                  aria-labelledby={titleId}
                  className="border-t border-border pt-3 pb-3 first:border-t-0 first:pt-0"
                >
                  {/* A label, not a link: no hover, no pointer. */}
                  <p
                    id={titleId}
                    className="flex items-center gap-2 px-3 pb-2 text-xs font-semibold tracking-[0.06em] text-foreground uppercase"
                  >
                    {group.label}
                    {current && <span aria-hidden="true" className="size-1.5 rounded-full bg-wayfinding" />}
                  </p>
                  {group.label === "Organisation" &&
                    (isSuper ? (
                      <OrganisationPicker tenantId={tenantId} className="mb-2 px-1" />
                    ) : (
                      <p className="px-3 pb-2 text-sm font-semibold">{user.tenant_name}</p>
                    ))}
                  {/* Indented under the title on a hairline, so the pages read as the group's own. */}
                  <ul className={cn("ml-3 space-y-0.5 border-l", current ? "border-foreground/25" : "border-border")}>
                    {group.items.map((item) => {
                      const active = pathname === item.path;
                      return (
                        <li key={item.path}>
                          <NavLink
                            to={href(item)}
                            aria-current={active ? "page" : undefined}
                            className={cn(
                              "-ml-px flex items-baseline justify-between gap-2 rounded-r-md px-3 py-1.5 text-sm font-normal no-underline transition-colors hover:bg-muted",
                              active
                                ? "bg-card font-semibold text-foreground shadow-[inset_3px_0_0_var(--wayfinding)]"
                                : "text-muted-foreground hover:text-foreground",
                            )}
                          >
                            {item.label}
                            {item.path === "/settings/setup" && <SetupProgress tenantId={tenantId} />}
                          </NavLink>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })}
          </nav>
        </div>
      </aside>
      <div className="min-w-0">
        <Outlet />
      </div>
    </div>
  );
}

/** "2 of 6" beside Setup until the required steps are done; nothing once they are. */
function SetupProgress({ tenantId }: { tenantId: number | null }) {
  const setup = useQuery({ ...setupQuery(tenantId ?? 0), enabled: tenantId !== null, staleTime: 30_000 });
  const data = setup.data;
  if (!data || data.required_done >= data.required_total) return null;
  return (
    <span className="text-xs font-normal text-muted-foreground tabular-nums">
      {data.required_done} of {data.required_total}
      <span className="sr-only"> required steps done</span>
    </span>
  );
}

/** Super admins change any organisation: pick one here and every Organisation page follows. */
function OrganisationPicker({ tenantId, className }: { tenantId: number | null; className?: string }) {
  const id = useId();
  const tenants = useQuery(tenantsQuery());
  const board = useQuery(boardQuery());
  const chosen = board.data?.organisations.find((r) => r.id === tenantId);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const list = tenants.data ?? [];
  // Switching organisation keeps you on the page you're on when it is one organisation's.
  const scopedPath = SCOPED_PATHS.includes(pathname) ? pathname : FIRST_ORGANISATION_PAGE;
  // Once the plate names the organisation, the menu only offers the others, so the name isn't said twice.
  const options = chosen ? list.filter((t) => t.id !== chosen.id) : list;
  return (
    <div className={cn("space-y-2", className)}>
      {chosen && (
        <div className="rounded-md border bg-card px-3 py-2.5">
          <IdentityPlate row={chosen} />
        </div>
      )}
      <label htmlFor={id} className="sr-only">
        {chosen ? "Switch organisation" : "Organisation"}
      </label>
      {(!chosen || options.length > 0) && (
        <NativeSelect
          id={id}
          value={chosen ? "" : (tenantId ?? "")}
          onChange={(e) => e.target.value && void navigate(`${scopedPath}?tenant_id=${e.target.value}`)}
          className={cn(chosen && "text-muted-foreground")}
        >
          {chosen ? (
            <option value="" disabled>
              Switch organisation…
            </option>
          ) : (
            tenantId === null && <option value="">Choose an organisation</option>
          )}
          {options.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
              {t.is_active ? "" : " (deactivated)"}
            </option>
          ))}
        </NativeSelect>
      )}
      {list.length === 0 && !tenants.isPending && (
        <p className="px-1 text-xs text-muted-foreground">
          No organisations yet. <Link to="/settings/organisations">Add one</Link>.
        </p>
      )}
    </div>
  );
}

/** /settings: straight to the right page. Old ?tenant_id= links keep working. */
export function SettingsHome() {
  const user = useUser();
  const [params] = useSearchParams();
  const tenantId = params.get("tenant_id");
  if (tenantId) return <Navigate to={`${FIRST_ORGANISATION_PAGE}?tenant_id=${tenantId}`} replace />;
  return <Navigate to={isSuperRole(user.role) ? "/settings/organisations" : FIRST_ORGANISATION_PAGE} replace />;
}
