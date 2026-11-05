import { Building2Icon } from "lucide-react";
import { useEffect, useRef } from "react";
import { Outlet, useLocation } from "react-router";
import { Separator } from "@/components/ui/separator";
import { SidebarInset, SidebarProvider, SidebarTrigger, useSidebar } from "@/components/ui/sidebar";
import { useUser } from "@/auth/auth";
import { SettingsSearchShortcut } from "@/features/settings-search/SettingsSearch";
import { useTenantNames } from "@/features/tenants/api";
import { useNow } from "@/hooks/use-now";
import { clockIn, dayLineIn } from "@/lib/format";
import { msSinceLastRefresh, refreshSession } from "@/lib/session";
import { AppSidebar } from "./AppSidebar";
import { ThemeMenu, UserMenu } from "./HeaderMenus";

const KEEP_ALIVE_MS = 10 * 60_000;

/** The 15-minute access token is refreshed while the app is open and visible. */
function useKeepAlive() {
  useEffect(() => {
    const tick = () => {
      if (document.visibilityState === "visible") void refreshSession();
    };
    const timer = setInterval(tick, KEEP_ALIVE_MS);
    // After the laptop wakes or the tab comes back, refresh straight away if it's been a while.
    const onVisible = () => {
      if (document.visibilityState === "visible" && msSinceLastRefresh() > KEEP_ALIVE_MS) void refreshSession();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
}

/** Closes the mobile menu and moves focus to the new page after every navigation. */
function useRouteChangeEffects(mainRef: React.RefObject<HTMLElement | null>) {
  const { pathname } = useLocation();
  const { setOpenMobile } = useSidebar();
  const first = useRef(true);
  useEffect(() => {
    setOpenMobile(false);
    if (first.current) {
      first.current = false;
      return;
    }
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [pathname, setOpenMobile, mainRef]);
}

/**
 * Which organisation you're looking at. Client staff always see their own; a super admin sees the one in
 * context (an organisation's page, or settings scoped to one) and nothing on platform-wide pages, where the
 * page title already says where they are.
 */
function OrgName() {
  const user = useUser();
  const { pathname, search } = useLocation();
  const tenantNames = useTenantNames();
  const isSuper = user.role === "super_admin";
  const inContext = isSuper
    ? Number(/^\/organisations\/(\d+)/.exec(pathname)?.[1] ?? new URLSearchParams(search).get("tenant_id")) || null
    : null;
  const name = isSuper ? (inContext ? tenantNames.get(inContext) : undefined) : (user.tenant_name ?? "Your organisation");
  if (!name) return null;
  return (
    <>
      <Separator orientation="vertical" className="mr-1 data-vertical:h-4 data-vertical:self-center" />
      <span className="flex min-w-0 items-center gap-2 text-sm text-muted-foreground">
        <Building2Icon className="size-4 shrink-0" aria-hidden="true" />
        <span className="truncate">{name}</span>
      </span>
    </>
  );
}

/** The signed-in user's own clock (the organisation's zone; UTC for super admins). */
function HeaderClock() {
  const user = useUser();
  const now = useNow();
  const zone = user.time_zone || "UTC";
  const { time, zone: short } = clockIn(zone, now);
  return (
    <p className="mr-3 hidden text-sm text-muted-foreground tabular-nums sm:block">
      {dayLineIn(zone, now)} · <time className="font-semibold text-foreground">{time}</time> {short}
    </p>
  );
}

function ShellContent() {
  const mainRef = useRef<HTMLElement>(null);
  useRouteChangeEffects(mainRef);
  useKeepAlive();

  return (
    <SidebarInset>
      <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-2 border-b bg-card px-3 sm:px-4">
        <SidebarTrigger aria-label="Toggle navigation" />
        <OrgName />
        <div className="ml-auto flex items-center gap-1">
          <HeaderClock />
          <ThemeMenu />
          <UserMenu />
        </div>
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} className="flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <div className="mx-auto w-full max-w-7xl">
          <Outlet />
        </div>
      </main>
    </SidebarInset>
  );
}

export function AppShell() {
  return (
    <SidebarProvider>
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <AppSidebar />
      <ShellContent />
      <SettingsSearchShortcut />
    </SidebarProvider>
  );
}
