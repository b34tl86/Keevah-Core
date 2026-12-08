// One place for every setting, grouped by the question someone opens Settings with: how calls are answered
// (Receptionist), where they go (Routing), what's sent and kept (Alerts and records), who and what connects (Access), the
// platform's (super admins) and your own account.
import { useQuery } from "@tanstack/react-query";
import { ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { NativeSelect } from "@/components/ui/native-select";
import { boardQuery } from "@/features/board/api";
import { IdentityPlate } from "@/features/board/parts";
import { SettingsSearchBox } from "@/features/settings-search/SettingsSearch";
import { setupQuery } from "@/features/setup/api";
import { tenantsQuery } from "@/features/tenants/api";
import { useIsMobile } from "@/hooks/use-mobile";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { parseTenantId } from "@/lib/params";
import { can, type Capability } from "@/lib/capabilities";
import type { Me } from "@/types/api";
import { canOpenFormPage } from "./pages";
import type { FormPageId } from "./settings-form";

interface Item {
  path: string;
  label: string;
  /** Carries ?tenant_id= so a super admin stays on the organisation they picked. */
  scoped?: boolean;
  /** Shown with this capability (the API refuses everyone else too). */
  cap?: Capability;
  /** One of the organisation's settings pages: shown when the person can change something on it. */
  form?: FormPageId;
}

const itemVisible = (item: Item, me: Me) =>
  (item.cap === undefined || can(me, item.cap)) && (item.form === undefined || canOpenFormPage(me, item.form));

/** The first organisation page, where switching organisation lands from a page that isn't about one. */
const FIRST_ORGANISATION_PAGE = "/settings/receptionist";

const ORGANISATION_GROUPS: Array<{ label: string; items: Item[] }> = [
  {
    label: "Organisation",
    items: [
      { path: "/settings/setup", label: "Setup", scoped: true, cap: "setup.run" },
      { path: "/settings/branding", label: "Branding", scoped: true, cap: "branding.manage" },
    ],
  },
  {
    label: "Receptionist",
    items: [
      { path: "/settings/receptionist", label: "Voice and greeting", scoped: true, form: "receptionist" },
      { path: "/settings/ai-notice", label: "AI notice", scoped: true, form: "ai-notice" },
      { path: "/settings/knowledge", label: "Knowledge", scoped: true, cap: "knowledge.view" },
      { path: "/settings/appointments", label: "Appointments", scoped: true, cap: "appointments.manage" },
      { path: "/settings/hours", label: "Opening hours", scoped: true, form: "hours" },
      { path: "/settings/call-timing", label: "Call timing", scoped: true, form: "call-timing" },
      { path: "/settings/waiting-audio", label: "Waiting audio", scoped: true, form: "waiting-audio" },
    ],
  },
  {
    label: "Routing",
    items: [
      { path: "/settings/departments", label: "Departments", scoped: true, form: "departments" },
      { path: "/settings/staff", label: "Staff directory", scoped: true, form: "staff" },
      { path: "/settings/dial-out", label: "Dialling out", scoped: true, form: "dial-out" },
      { path: "/settings/contacts", label: "Contacts", scoped: true, cap: "contacts.view" },
      { path: "/settings/blocked-numbers", label: "Blocked numbers", scoped: true, cap: "calls.block" },
    ],
  },
  {
    label: "Alerts and records",
    items: [
      { path: "/settings/email-summaries", label: "Email summaries", scoped: true, form: "email" },
      { path: "/settings/retention", label: "Data retention", scoped: true, form: "retention" },
      { path: "/settings/usage", label: "Usage", scoped: true, cap: "usage.view" },
    ],
  },
  {
    label: "Access",
    items: [
      { path: "/settings/members", label: "Members", scoped: true, cap: "members.view" },
      { path: "/settings/roles", label: "Roles & permissions", scoped: true, cap: "roles.manage" },
      { path: "/settings/phone-system", label: "Phone system", scoped: true, form: "phone-system" },
    ],
  },
  {
    label: "Integrations",
    items: [
      { path: "/settings/webhooks", label: "Webhooks", scoped: true, cap: "integrations.manage" },
      { path: "/settings/api-tokens", label: "API tokens", scoped: true, cap: "integrations.manage" },
    ],
  },
  {
    label: "Privacy",
    items: [{ path: "/settings/caller-data", label: "Caller data requests", scoped: true, cap: "callers.data_requests" }],
  },
];

/** The pages that are about one organisation, so switching organisation keeps you on them. */
const SCOPED_PATHS = ORGANISATION_GROUPS.flatMap((g) => g.items.map((i) => i.path));

function groupsFor(me: Me): Array<{ label: string; items: Item[] }> {
  const isSuper = me.is_super_admin;
  const groups = [
    ...ORGANISATION_GROUPS,
    ...(isSuper
      ? [
          {
            label: "Platform",
            items: [
              { path: "/settings/organisations", label: "Organisations" },
              { path: "/settings/accounts", label: "Accounts" },
              { path: "/settings/email", label: "Email server" },
              { path: "/settings/ai-models", label: "AI models" },
              { path: "/settings/calendar-apps", label: "Calendar apps" },
              { path: "/settings/platform-usage", label: "AI cost" },
              { path: "/settings/platform-blocked-numbers", label: "Blocked numbers" },
              { path: "/settings/security", label: "Sign-in security" },
              { path: "/settings/backups", label: "Backups" },
              { path: "/settings/version", label: "Version" },
            ],
          },
        ]
      : []),
    { label: "You", items: [{ path: "/account", label: "My account" }] },
  ];
  return groups
    .map((g) => ({ ...g, items: g.items.filter((item: Item) => itemVisible(item, me)) }))
    .filter((g) => g.items.length > 0 || g.label === "Organisation");
}

/** Every settings page this person can open (not their own account), in menu order. */
// eslint-disable-next-line react-refresh/only-export-components -- a plain helper the tests and phone list share
export function settingsPages(me: Me): Array<{ path: string; label: string }> {
  return groupsFor(me)
    .flatMap((g) => g.items)
    .filter((item) => item.path !== "/account")
    .map(({ path, label }) => ({ path, label }));
}

export function SettingsLayout() {
  const user = useUser();
  const isSuper = user.is_super_admin;
  const [params] = useSearchParams();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  const groups = groupsFor(user);
  const isMobile = useIsMobile();
  const navId = useId();
  // One group open at a time, so the menu fits the screen: the one you opened on this page, otherwise the current
  // page's group. Going to another page opens that page's group.
  const [opened, setOpened] = useState<{ path: string; label: string | null }>({ path: "", label: null });
  const openGroup =
    opened.path === pathname ? opened.label : groups.find((g) => g.items.some((i) => i.path === pathname))?.label;
  const href = (item: Item) => (item.scoped && isSuper && tenantId ? `${item.path}?tenant_id=${tenantId}` : item.path);
  // A link to a section or a field ("#pbx" from the setup checklist, "#call-ring_seconds" from the search) opens there,
  // on whichever settings page it is.
  useScrollToHash();

  // Phones: no menu here (the list at /settings is it); each page has a way back to the list.
  if (isMobile) {
    return (
      <div>
        {pathname !== "/settings" && settingsPages(user).length > 1 && (
          <Link
            to={isSuper && tenantId ? `/settings?tenant_id=${tenantId}` : "/settings"}
            className="mb-3 -ms-2 inline-flex min-h-11 items-center gap-1 px-2 text-sm font-medium text-muted-foreground no-underline hover:text-foreground"
          >
            <ChevronLeftIcon className="size-4 rtl:rotate-180" aria-hidden="true" />
            Settings
          </Link>
        )}
        <div className="min-w-0">
          <Outlet />
        </div>
      </div>
    );
  }

  return (
    <div className="lg:grid lg:grid-cols-[13.5rem_minmax(0,1fr)] lg:gap-10">
      <aside className="mb-6 lg:mb-0">
        {/* The folded groups keep it within the screen; on a very short one it still scrolls on its own. */}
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
              // Organisation (the plate, the picker and Setup) always shows; every other group folds away.
              const fixed = group.label === "Organisation";
              const open = fixed || openGroup === group.label;
              const titleId = `${navId}-group-${index}`;
              const panelId = `${navId}-panel-${index}`;
              const marker = current && <span aria-hidden="true" className="size-1.5 rounded-full bg-wayfinding" />;
              return (
                // A labelled group, so a screen reader names the group as you move into its links.
                <div
                  key={group.label}
                  role="group"
                  aria-labelledby={titleId}
                  className="border-t border-border py-1.5 first:border-t-0 first:pt-0"
                >
                  {fixed ? (
                    <p
                      id={titleId}
                      className="flex items-center gap-2 px-3 pb-2 text-xs font-semibold tracking-[0.06em] text-foreground uppercase"
                    >
                      {group.label}
                      {marker}
                    </p>
                  ) : (
                    <button
                      type="button"
                      id={titleId}
                      aria-expanded={open}
                      aria-controls={panelId}
                      onClick={() => setOpened({ path: pathname, label: open ? null : group.label })}
                      className="flex w-full cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-left text-xs font-semibold tracking-[0.06em] text-foreground uppercase transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    >
                      {group.label}
                      {marker}
                      <ChevronDownIcon
                        aria-hidden="true"
                        className={cn(
                          "ml-auto size-4 text-muted-foreground transition-transform duration-200 ease-out motion-reduce:transition-none",
                          open && "rotate-180",
                        )}
                      />
                    </button>
                  )}
                  {fixed &&
                    (isSuper ? (
                      <OrganisationPicker tenantId={tenantId} className="mb-2 px-1" />
                    ) : (
                      <p className="px-3 pb-2 text-sm font-semibold">{user.active?.tenant_name}</p>
                    ))}
                  {/* Folds by animating the row's height from 0fr to 1fr; a closed group is out of the tab order and
                      hidden from screen readers. */}
                  <div
                    id={panelId}
                    inert={!open}
                    aria-hidden={!open || undefined}
                    className={cn(
                      "grid transition-[grid-template-rows] duration-200 ease-out motion-reduce:transition-none",
                      open ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
                    )}
                  >
                    <div className="overflow-hidden">
                      {/* Indented under the title on a hairline, so the pages read as the group's own. */}
                      <ul
                        className={cn(
                          "mb-1 ml-3 space-y-0.5 border-l",
                          !fixed && "mt-0.5",
                          current ? "border-foreground/25" : "border-border",
                        )}
                      >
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
                  </div>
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
  // Switching organisation keeps you on the page you are on when it is one organisation's, or the phone list at /settings.
  const scopedPath = pathname === "/settings" || SCOPED_PATHS.includes(pathname) ? pathname : FIRST_ORGANISATION_PAGE;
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

/** /settings: straight to the right page: the first one the person can use. Old ?tenant_id= links keep working. */
export function SettingsHome() {
  const user = useUser();
  const isMobile = useIsMobile();
  const [params] = useSearchParams();
  const tenantId = params.get("tenant_id");
  // Phones: the list of pages is the home, unless there's only one page to go to.
  if (isMobile && settingsPages(user).length > 1) return <SettingsPhoneList />;
  if (tenantId) return <Navigate to={`${FIRST_ORGANISATION_PAGE}?tenant_id=${tenantId}`} replace />;
  if (user.is_super_admin) return <Navigate to="/settings/organisations" replace />;
  // Setup is a checklist, not a page of settings, and Branding is a finishing touch: start at the first other page of
  // settings this person can use, and fall back to Branding for someone who can use nothing else.
  const pages = ORGANISATION_GROUPS.flatMap((g) => g.items).filter((item) => item.path !== "/settings/setup" && itemVisible(item, user));
  const first = pages.find((item) => item.path !== "/settings/branding") ?? pages[0];
  return <Navigate to={first?.path ?? "/account"} replace />;
}

/** Phones: /settings is the list of pages, grouped as the menu is, with the search at the top. Names only. */
export function SettingsPhoneList() {
  useDocumentTitle("Settings");
  const user = useUser();
  const isSuper = user.is_super_admin;
  const [params] = useSearchParams();
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  const href = (item: Item) => (item.scoped && isSuper && tenantId ? `${item.path}?tenant_id=${tenantId}` : item.path);
  const groups = groupsFor(user)
    .map((g) => ({ ...g, items: g.items.filter((i) => i.path !== "/account") }))
    .filter((g) => g.items.length > 0);
  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      <SettingsSearchBox />
      {isSuper && <OrganisationPicker tenantId={tenantId} />}
      <div className="divide-y rounded-md border bg-card">
        {groups.map((group, index) => (
          <section key={group.label} aria-labelledby={`settings-list-${index}`} className="py-2">
            <h2 id={`settings-list-${index}`} className="px-4 py-2 text-xs font-semibold tracking-[0.08em] uppercase">
              {group.label}
            </h2>
            <ul>
              {group.items.map((item) => (
                <li key={item.path}>
                  <Link to={href(item)} className="flex h-[52px] items-center gap-3 px-4 text-sm text-muted-foreground no-underline active:bg-muted">
                    <span className="flex-1">{item.label}</span>
                    <ChevronRightIcon className="size-4 rtl:rotate-180" aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
