import { createBrowserRouter, type RouteObject } from "react-router";
import { PublicOnly, RequireAuth, RequireCap, RequireRole } from "@/auth/guards";
import { AppShell } from "@/components/layout/AppShell";
import { LegacyRedirect } from "@/components/layout/LegacyRedirect";
import { NotFoundPage } from "@/features/errors/ErrorPages";
import { SETTINGS_CAPS } from "@/components/layout/nav";

/** The organisation settings pages under /settings/, as in features/settings/pages.ts (a test keeps them in step). */
export const SETTINGS_PAGE_SLUGS = [
  "receptionist",
  "ai-notice",
  "waiting-audio",
  "hours",
  "call-timing",
  "departments",
  "staff",
  "dial-out",
  "email-summaries",
  "retention",
  "phone-system",
] as const;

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
  // An organisation's own sign-in page (#22): its look, then the same pages as above and /set-password below.
  // OrgSignin comes in the sign-in page's chunk (see OrgSignin.tsx); the sign-in page sits in a pathless PublicOnly
  // route, as an index route can't have children.
  {
    path: "/o/:short",
    lazy: async () => ({ Component: (await import("@/features/login/LoginPage")).OrgSignin }),
    children: [
      {
        element: <PublicOnly />,
        children: [{ index: true, lazy: async () => ({ Component: (await import("@/features/login/LoginPage")).LoginPage }) }],
      },
      {
        path: "forgot-password",
        lazy: async () => ({ Component: (await import("@/features/login/ForgotPasswordPage")).ForgotPasswordPage }),
      },
      {
        path: "set-password",
        lazy: async () => ({ Component: (await import("@/features/login/AcceptInvitePage")).AcceptInvitePage }),
      },
      // Anything else goes to the sign-in page, which owns the stylesheet the server links for every path here.
      { path: "*", lazy: async () => ({ Component: (await import("@/features/login/LoginPage")).SigninRedirect }) },
    ],
  },
  // Public: the first visit (creates the first super admin), then the Gemini key and the first organisation.
  {
    path: "/welcome",
    lazy: async () => ({ Component: (await import("@/features/welcome/WelcomePage")).WelcomePage }),
  },
  // Public: an emailed invite's link (its token after "#") lands here, signed in or not.
  {
    path: "/set-password",
    lazy: async () => ({ Component: (await import("@/features/login/AcceptInvitePage")).AcceptInvitePage }),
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
      { path: "reception", lazy: async () => ({ Component: (await import("@/features/reception/ReceptionPage")).ReceptionPage }) },
      {
        element: <RequireCap cap="calls.view" />,
        children: [
      {
        path: "messages",
        lazy: async () => ({ Component: (await import("@/features/messages/MessagesPage")).MessagesPage }),
      },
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
        ],
      },
      {
        element: <RequireCap cap="appointments.view" />,
        children: [
          {
            path: "appointments",
            lazy: async () => ({ Component: (await import("@/features/appointments/AppointmentsPage")).AppointmentsPage }),
          },
        ],
      },
      // Where Google or Microsoft send the browser back after connecting a calendar. The API checks who may.
      {
        path: "calendar/callback",
        lazy: async () => ({ Component: (await import("@/features/appointments/CalendarCallbackPage")).CalendarCallbackPage }),
      },
      { path: "more", lazy: async () => ({ Component: (await import("@/components/layout/MorePage")).MorePage }) },
      {
        path: "account",
        lazy: async () => ({ Component: (await import("@/features/account/AccountShell")).AccountShell }),
        children: [
          { index: true, lazy: async () => ({ Component: (await import("@/features/account/AccountPage")).AccountPage }) },
        ],
      },
      {
        element: <RequireCap cap="audit.view" />,
        children: [
          { path: "audit", lazy: async () => ({ Component: (await import("@/features/audit/AuditLogPage")).AuditLogPage }) },
          { path: "audit/people/:userId", lazy: async () => ({ Component: (await import("@/features/audit/PersonActivityPage")).PersonActivityPage }) },
        ],
      },
      // About Keevah (#62): getting started, what Keevah can do and what's new.
      {
        element: <RequireCap cap="guide.view" />,
        children: [
          { path: "about", lazy: async () => ({ Component: (await import("@/features/guide/GuidePage")).GuidePage }) },
          { path: "about/guide", lazy: async () => ({ Component: (await import("@/features/guide/ManualIndexPage")).ManualIndexPage }) },
          { path: "about/guide/:anchor", lazy: async () => ({ Component: (await import("@/features/guide/ManualPage")).ManualPage }) },
        ],
      },
      {
        element: <RequireCap cap="reports.view" />,
        children: [
          { path: "reports", lazy: async () => ({ Component: (await import("@/features/reports/ReportsPage")).ReportsPage }) },
          { path: "reports/:key", lazy: async () => ({ Component: (await import("@/features/reports/ReportPage")).ReportPage }) },
          { path: "reports/t/:id", lazy: async () => ({ Component: (await import("@/features/reports/TemplatePage")).TemplatePage }) },
          // Building a report needs Build and save reports too; the reports.view guard above still turns everyone else away.
          {
            element: <RequireCap cap="reports.build" />,
            children: [
              { path: "reports/new", lazy: async () => ({ Component: (await import("@/features/reports/builder/BuilderPage")).BuilderPage }) },
              { path: "reports/t/:id/edit", lazy: async () => ({ Component: (await import("@/features/reports/builder/BuilderPage")).BuilderPage }) },
            ],
          },
        ],
      },
      {
        // Settings opens for anyone who can use one of its pages; each page checks its own capability.
        element: <RequireCap cap={SETTINGS_CAPS} />,
        children: [
          // One place for every setting: the organisation's, the platform's (super admins) and your own.
          {
            path: "settings",
            lazy: async () => ({ Component: (await import("@/features/settings/SettingsLayout")).SettingsLayout }),
            children: [
              { index: true, lazy: async () => ({ Component: (await import("@/features/settings/SettingsLayout")).SettingsHome }) },
              { element: <RequireCap cap="setup.run" />, children: [{ path: "setup", lazy: async () => ({ Component: (await import("@/features/setup/SetupPage")).SetupPage }) }] },
              // The old single page: its links go to the page that has that setting now.
              {
                path: "reception",
                lazy: async () => ({ Component: (await import("@/features/settings/SettingsPage")).ReceptionRedirect }),
              },
              // The organisation's settings, a page per job (features/settings/pages.ts). Listed here so the router
              // doesn't load the settings form up front.
              {
                element: <RequireCap cap={["settings.view", "settings.staff", "settings.sharing"]} />,
                children: SETTINGS_PAGE_SLUGS.map((slug) => ({
                path: slug,
                lazy: async () => {
                  const [{ SettingsPage }, { FORM_PAGES }] = await Promise.all([
                    import("@/features/settings/SettingsPage"),
                    import("@/features/settings/pages"),
                  ]);
                  const page = Object.values(FORM_PAGES).find((p) => p.path === `/settings/${slug}`)!;
                  return { Component: () => <SettingsPage page={page} /> };
                },
                })),
              },
              { element: <RequireCap cap="knowledge.view" />, children: [{ path: "knowledge", lazy: async () => ({ Component: (await import("@/features/knowledge/KnowledgePage")).KnowledgePage }) }] },
              { element: <RequireCap cap="appointments.manage" />, children: [{ path: "appointments", lazy: async () => ({ Component: (await import("@/features/appointments/AppointmentsSettingsPage")).AppointmentsSettingsPage }) }] },
              { element: <RequireCap cap="branding.manage" />, children: [{ path: "branding", lazy: async () => ({ Component: (await import("@/features/branding/BrandingPage")).BrandingPage }) }] },
              { element: <RequireCap cap="contacts.view" />, children: [{ path: "contacts", lazy: async () => ({ Component: (await import("@/features/contacts/ContactsPage")).ContactsPage }) }] },
              { element: <RequireCap cap="calls.block" />, children: [{ path: "blocked-numbers", lazy: async () => ({ Component: (await import("@/features/call-blocking/BlockedNumbersPage")).BlockedNumbersPage }) }] },
              { element: <RequireCap cap="members.view" />, children: [{ path: "members", lazy: async () => ({ Component: (await import("@/features/members/MembersPage")).MembersPage }) }] },
              { element: <RequireCap cap="roles.manage" />, children: [{ path: "roles", lazy: async () => ({ Component: (await import("@/features/roles/RolesPage")).RolesPage }) }] },
              // The old Users page: an organisation's people are its Members now.
              { path: "users", element: <LegacyRedirect to="/settings/members" /> },
              { element: <RequireCap cap="usage.view" />, children: [{ path: "usage", lazy: async () => ({ Component: (await import("@/features/usage/UsagePage")).UsagePage }) }] },
              // Integrations (#40): webhooks and API tokens.
              { element: <RequireCap cap="integrations.manage" />, children: [{ path: "webhooks", lazy: async () => ({ Component: (await import("@/features/integrations/WebhooksPage")).WebhooksPage }) }] },
              { element: <RequireCap cap="integrations.manage" />, children: [{ path: "api-tokens", lazy: async () => ({ Component: (await import("@/features/integrations/ApiTokensPage")).ApiTokensPage }) }] },
              // Privacy (#37): caller data requests.
              { element: <RequireCap cap="callers.data_requests" />, children: [{ path: "caller-data", lazy: async () => ({ Component: (await import("@/features/caller-data/CallerDataPage")).CallerDataPage }) }] },
              {
                element: <RequireRole />,
                children: [
                  {
                    path: "organisations",
                    lazy: async () => ({ Component: (await import("@/features/tenants/TenantsPage")).TenantsPage }),
                  },
                  { path: "accounts", lazy: async () => ({ Component: (await import("@/features/users/UsersPage")).UsersPage }) },
                  {
                    path: "email",
                    lazy: async () => ({ Component: (await import("@/features/platform/EmailServerPage")).EmailServerPage }),
                  },
                  {
                    path: "ai-models",
                    lazy: async () => ({ Component: (await import("@/features/platform/AiModelsPage")).AiModelsPage }),
                  },
                  {
                    path: "calendar-apps",
                    lazy: async () => ({ Component: (await import("@/features/platform/CalendarAppsPage")).CalendarAppsPage }),
                  },
                  {
                    path: "platform-usage",
                    lazy: async () => ({ Component: (await import("@/features/usage/PlatformUsagePage")).PlatformUsagePage }),
                  },
                  {
                    path: "platform-blocked-numbers",
                    lazy: async () => ({ Component: (await import("@/features/call-blocking/BlockedNumbersPage")).PlatformBlockedNumbersPage }),
                  },
                  {
                    path: "security",
                    lazy: async () => ({ Component: (await import("@/features/platform/SecurityPage")).SecurityPage }),
                  },
                  {
                    path: "backups",
                    lazy: async () => ({ Component: (await import("@/features/platform/BackupsPage")).BackupsPage }),
                  },
                  {
                    path: "version",
                    lazy: async () => ({ Component: (await import("@/features/system/VersionPage")).VersionPage }),
                  },
                ],
              },
            ],
          },
          { path: "users", element: <LegacyRedirect to="/settings/members" /> },
        ],
      },
      {
        element: <RequireRole />,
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
