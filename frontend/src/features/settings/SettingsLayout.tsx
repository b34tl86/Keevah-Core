// One place for every setting: the organisation's (setup, reception, call handling, email, hours, retention, knowledge,
// contacts, users, usage), the platform's (organisations, email server, AI models, usage and AI cost, sign-in security) and your
// own account.
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { NativeSelect } from "@/components/ui/native-select";
import { boardQuery } from "@/features/board/api";
import { IdentityPlate } from "@/features/board/parts";
import { SettingsSearchBox } from "@/features/settings-search/SettingsSearch";
import { tenantsQuery } from "@/features/tenants/api";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { parseTenantId } from "@/lib/params";
import { ADMIN_ROLES, isSuper as isSuperRole } from "@/lib/roles";
import type { Role } from "@/types/api";
import { SECTIONS } from "./settings-form";

interface Item {
  path: string;
  label: string;
  /** Carries ?tenant_id= so a super admin stays on the organisation they picked. */
  scoped?: boolean;
  /** Only these roles see it (the API refuses everyone else too). */
  roles?: readonly Role[];
}

/** The Organisation pages that are about one organisation, so switching organisation keeps you on them. */
const SCOPED_PATHS = [
  "/settings/setup",
  "/settings/reception",
  "/settings/knowledge",
  "/settings/contacts",
  "/settings/users",
  "/settings/usage",
];

function useGroups(isSuper: boolean, role: Role): Array<{ label: string; items: Item[] }> {
  const groups = [
    {
      label: "Organisation",
      items: [
        { path: "/settings/setup", label: "Setup", scoped: true, roles: ADMIN_ROLES },
        { path: "/settings/reception", label: "Reception settings", scoped: true },
        { path: "/settings/knowledge", label: "Knowledge", scoped: true },
        { path: "/settings/contacts", label: "Contacts", scoped: true, roles: ADMIN_ROLES },
        { path: "/settings/users", label: "Users", scoped: true },
        { path: "/settings/usage", label: "Usage", scoped: true, roles: ADMIN_ROLES },
      ],
    },
    ...(isSuper
      ? [
          {
            label: "Platform",
            items: [
              { path: "/settings/organisations", label: "Organisations" },
              { path: "/settings/email", label: "Email server" },
              { path: "/settings/ai-models", label: "AI models" },
              { path: "/settings/platform-usage", label: "Usage & AI cost" },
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
  const href = (item: Item) => (item.scoped && isSuper && tenantId ? `${item.path}?tenant_id=${tenantId}` : item.path);
  // A link to a section or a field ("#pbx" from the setup checklist, "#call-ring_seconds" from the search) opens there,
  // on whichever settings page it is.
  useScrollToHash();

  return (
    <div className="lg:grid lg:grid-cols-[13.5rem_minmax(0,1fr)] lg:gap-10">
      <aside className="mb-6 lg:mb-0">
        <div className="space-y-5 lg:sticky lg:top-20">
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
            {groups.map((group) => (
              <div key={group.label} className="mb-5">
                <p className="px-3 pb-1.5 text-xs font-semibold tracking-[0.06em] text-muted-foreground uppercase">
                  {group.label}
                </p>
                {group.label === "Organisation" &&
                  (isSuper ? (
                    <OrganisationPicker tenantId={tenantId} className="mb-2 px-1" />
                  ) : (
                    <p className="px-3 pb-2 text-sm font-semibold">{user.tenant_name}</p>
                  ))}
                <ul className="space-y-0.5">
                  {group.items.map((item) => {
                    const active = pathname === item.path;
                    return (
                      <li key={item.path}>
                        <NavLink
                          to={href(item)}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "block rounded-md px-3 py-1.5 text-sm no-underline transition-colors hover:bg-muted",
                            active
                              ? "bg-card font-semibold text-foreground shadow-[inset_3px_0_0_var(--wayfinding)]"
                              : "text-muted-foreground hover:text-foreground",
                          )}
                        >
                          {item.label}
                        </NavLink>
                        {active && item.path === "/settings/reception" && <SectionLinks />}
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>
        </div>
      </aside>
      <div className="min-w-0">
        <Outlet />
      </div>
    </div>
  );
}

/** The reception form's sections, under its menu item, so a long form is one click from any part. */
function SectionLinks() {
  return (
    <nav aria-label="Settings sections">
      <ul className="my-1 ml-3 space-y-0.5 border-l pl-2">
        {SECTIONS.map((section) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              className="block rounded px-2 py-1 text-[0.8125rem] text-muted-foreground no-underline hover:bg-muted hover:text-foreground"
            >
              {section.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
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
  const scopedPath = SCOPED_PATHS.includes(pathname) ? pathname : "/settings/reception";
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
  if (tenantId) return <Navigate to={`/settings/reception?tenant_id=${tenantId}`} replace />;
  return <Navigate to={isSuperRole(user.role) ? "/settings/organisations" : "/settings/reception"} replace />;
}
