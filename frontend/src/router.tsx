import { createBrowserRouter, type RouteObject } from "react-router";
import { PublicOnly, RequireAuth, RequireRole } from "@/auth/guards";
import { AppShell } from "@/components/layout/AppShell";
import { LegacyRedirect } from "@/components/layout/LegacyRedirect";
import { NotFoundPage } from "@/features/errors/ErrorPages";
import { ADMIN_ROLES, SUPER_ADMIN_ONLY } from "@/lib/roles";

// Old addresses redirect so bookmarks keep working. Every page, login included, is lazy-loaded so the
// form libraries stay out of the first download; the shell and auth are eager.
export const routes: RouteObject[] = [
  {
    path: "/login",
    element: <PublicOnly />,
    children: [{ index: true, lazy: async () => ({ Component: (await import("@/features/login/LoginPage")).LoginPage }) }],
  },
  {
    path: "/forgot-password",
    lazy: async () => ({ Component: (await import("@/features/login/ForgotPasswordPage")).ForgotPasswordPage }),
  },
  // Public: the first visit (creates the first super admin), then the Gemini key and the first organisation.
  {
    path: "/welcome",
    lazy: async () => ({ Component: (await import("@/features/welcome/WelcomePage")).WelcomePage }),
  },
  // Public: an emailed invite's link (its token after "#") lands here, signed in or not.
  {
    path: "/set-password",
    lazy: async () => ({ Component: (await import("@/features/login/SetPasswordPage")).SetPasswordPage }),
  },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      // The operator's board of every organisation; everyone else lands on their own organisation.
      { index: true, lazy: async () => ({ Component: (await import("@/features/home/HomePage")).HomePage }) },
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
          { path: "audit", lazy: async () => ({ Component: (await import("@/features/audit/AuditLogPage")).AuditLogPage }) },
          // One place for every setting: the organisation's, the platform's (super admins) and your own.
          {
            path: "settings",
            lazy: async () => ({ Component: (await import("@/features/settings/SettingsLayout")).SettingsLayout }),
            children: [
              { index: true, lazy: async () => ({ Component: (await import("@/features/settings/SettingsLayout")).SettingsHome }) },
              { path: "setup", lazy: async () => ({ Component: (await import("@/features/setup/SetupPage")).SetupPage }) },
              {
                path: "reception",
                lazy: async () => ({ Component: (await import("@/features/settings/SettingsPage")).SettingsPage }),
              },
              {
                path: "knowledge",
                lazy: async () => ({ Component: (await import("@/features/knowledge/KnowledgePage")).KnowledgePage }),
              },
              {
                path: "contacts",
                lazy: async () => ({ Component: (await import("@/features/contacts/ContactsPage")).ContactsPage }),
              },
              { path: "users", lazy: async () => ({ Component: (await import("@/features/users/UsersPage")).UsersPage }) },
              { path: "usage", lazy: async () => ({ Component: (await import("@/features/usage/UsagePage")).UsagePage }) },
              {
                element: <RequireRole roles={SUPER_ADMIN_ONLY} />,
                children: [
                  {
                    path: "organisations",
                    lazy: async () => ({ Component: (await import("@/features/tenants/TenantsPage")).TenantsPage }),
                  },
                  {
                    path: "email",
                    lazy: async () => ({ Component: (await import("@/features/platform/EmailServerPage")).EmailServerPage }),
                  },
                  {
                    path: "ai-models",
                    lazy: async () => ({ Component: (await import("@/features/platform/AiModelsPage")).AiModelsPage }),
                  },
                  {
                    path: "platform-usage",
                    lazy: async () => ({ Component: (await import("@/features/usage/PlatformUsagePage")).PlatformUsagePage }),
                  },
                  {
                    path: "security",
                    lazy: async () => ({ Component: (await import("@/features/platform/SecurityPage")).SecurityPage }),
                  },
                ],
              },
            ],
          },
          { path: "users", element: <LegacyRedirect to="/settings/users" /> },
        ],
      },
      {
        element: <RequireRole roles={SUPER_ADMIN_ONLY} />,
        children: [
          {
            path: "organisations/:tenantId",
            lazy: async () => ({ Component: (await import("@/features/dashboard/DashboardPage")).DashboardPage }),
          },
          { path: "tenants", element: <LegacyRedirect to="/settings/organisations" /> },
          { path: "system", lazy: async () => ({ Component: (await import("@/features/system/SystemPage")).SystemPage }) },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
