import { createBrowserRouter, type RouteObject } from "react-router";
import { PublicOnly, RequireAuth, RequireRole } from "@/auth/guards";
import { AppShell } from "@/components/layout/AppShell";
import { NotFoundPage } from "@/features/errors/ErrorPages";
import { ADMIN_ROLES, SUPER_ADMIN_ONLY } from "@/lib/roles";

// URLs match the old Jinja dashboard so bookmarks keep working. Every page, login included, is
// lazy-loaded so the form libraries stay out of the first download; the shell and auth are eager.
export const routes: RouteObject[] = [
  {
    path: "/login",
    element: <PublicOnly />,
    children: [{ index: true, lazy: async () => ({ Component: (await import("@/features/login/LoginPage")).LoginPage }) }],
  },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, lazy: async () => ({ Component: (await import("@/features/dashboard/DashboardPage")).DashboardPage }) },
      {
        path: "call-logs",
        lazy: async () => ({ Component: (await import("@/features/call-logs/CallLogsPage")).CallLogsPage }),
        children: [
          {
            path: ":callId",
            lazy: async () => ({ Component: (await import("@/features/call-logs/CallDetailSheet")).CallDetailRoute }),
          },
        ],
      },
      { path: "account", lazy: async () => ({ Component: (await import("@/features/account/AccountPage")).AccountPage }) },
      {
        element: <RequireRole roles={ADMIN_ROLES} />,
        children: [
          { path: "users", lazy: async () => ({ Component: (await import("@/features/users/UsersPage")).UsersPage }) },
          { path: "audit", lazy: async () => ({ Component: (await import("@/features/audit/AuditLogPage")).AuditLogPage }) },
          {
            path: "settings",
            lazy: async () => ({ Component: (await import("@/features/settings/SettingsPage")).SettingsPage }),
          },
        ],
      },
      {
        element: <RequireRole roles={SUPER_ADMIN_ONLY} />,
        children: [
          { path: "tenants", lazy: async () => ({ Component: (await import("@/features/tenants/TenantsPage")).TenantsPage }) },
          { path: "system", lazy: async () => ({ Component: (await import("@/features/system/SystemPage")).SystemPage }) },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
