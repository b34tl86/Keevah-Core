import { lazy, Suspense, useEffect, useRef } from "react";
import { Outlet, useLocation } from "react-router";
import { SidebarInset, SidebarProvider, SidebarTrigger, useSidebar } from "@/components/ui/sidebar";
import { useUser } from "@/auth/auth";
import { useOperatorBranding } from "@/auth/use-branding";
import { LiveCallsProvider, useLiveCallsContext } from "@/features/live/LiveCallsProvider";
import { SettingsSearchShortcut } from "@/features/settings-search/SettingsSearch";
import { useIsMobile } from "@/hooks/use-mobile";
import { useNow } from "@/hooks/use-now";
import { clockIn, dayLineIn } from "@/lib/format";
import { msSinceLastRefresh, refreshSession } from "@/lib/session";
import { BrandLogo } from "./BrandLogo";
import { AppSidebar } from "./AppSidebar";
import { ThemeMenu, UserMenu } from "./HeaderMenus";
import { OrganisationSwitcher } from "./OrganisationSwitcher";

const PhoneChrome = lazy(() => import("./PhoneChrome"));
// Chime, notification and tab-title count for live calls; loaded after the first screen.
const LiveAlerts = lazy(() => import("@/features/reception/LiveAlerts"));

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

/** The signed-in user's own clock (the organisation's zone; a super admin's own, else UTC). */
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
  useOperatorBranding();
  const isMobile = useIsMobile();
  const { enabled, calls } = useLiveCallsContext();
  const stripShows = enabled && calls.length > 0;
  // On phones the page makes room for the tab bar, and for the live strip only while it shows.
  // The same height, for a page's own fixed bar (the settings Save bar) to sit above: 0 from 768 px.
  const phoneBottom = isMobile
    ? `calc(64px + env(safe-area-inset-bottom)${stripShows ? " + 60px" : ""})`
    : "0px";
  const mainPadding = isMobile
    ? { paddingBottom: `calc(1.5rem + 64px + env(safe-area-inset-bottom)${stripShows ? " + 60px" : ""})` }
    : undefined;

  return (
    <SidebarInset style={{ "--phone-bottom": phoneBottom } as React.CSSProperties}>
      <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-2 border-b bg-card px-3 sm:px-4">
        {!isMobile && <SidebarTrigger aria-label="Toggle navigation" />}
        <BrandLogo className="max-h-6" />
        <OrganisationSwitcher />
        <div className="ml-auto flex items-center gap-1">
          {!isMobile && <HeaderClock />}
          {!isMobile && <ThemeMenu />}
          <UserMenu />
        </div>
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} style={mainPadding} className="flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <div className="mx-auto w-full max-w-7xl">
          <Outlet />
        </div>
      </main>
      {enabled && (
        <Suspense fallback={null}>
          <LiveAlerts />
        </Suspense>
      )}
      {isMobile && (
        <Suspense fallback={null}>
          <PhoneChrome />
        </Suspense>
      )}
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
      <LiveCallsProvider>
        <ShellContent />
      </LiveCallsProvider>
      <SettingsSearchShortcut />
    </SidebarProvider>
  );
}
