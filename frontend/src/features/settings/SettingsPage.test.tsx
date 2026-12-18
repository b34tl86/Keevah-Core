import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { toast } from "sonner";
import { withCaps } from "@/test/caps";
import { server, testFile } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { BoardRow } from "@/features/board/api";
import type { AiNotice, DepartmentOptions, Me, PbxTestResult, SmtpTestResult, Tenant, TenantUpdate } from "@/types/api";
import { SettingsHome, SettingsLayout } from "./SettingsLayout";
import { formPageRoutes } from "./page-routes";

// As in the app: the page lives inside the one Settings area, with its menu.
const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { index: true, element: <SettingsHome /> },
      ...formPageRoutes(),
      { path: "organisations", element: <p>Organisations page</p> },
      { path: "users", element: <p>Users page</p> },
    ],
  },
  { path: "/", element: <p>Overview page</p> },
];

const SAVED = "Settings saved. New calls use them immediately.";
const DEFAULT_TEMPLATE = "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call is transcribed.";
const DEFAULT_HEARD = "Hello, you're through to the AI assistant at Acme Corp. This call is transcribed.";
const defaultNotice: AiNotice = { enabled: true, text: DEFAULT_HEARD, is_default: true, audio_ready: true, problem: null };

// Sonner keeps toasts in a module-level store and replays active ones to the next <Toaster>.
afterEach(() => {
  toast.dismiss();
});

/** Registers every endpoint the page can call. PUT bodies are recorded in `puts`. */
function mockTenantApi({
  tenant = makeTenant(),
  get,
  put,
  testPbx,
  testSmtp,
  notice = defaultNotice,
  preview,
}: {
  tenant?: Tenant;
  get?: () => Response;
  put?: (body: TenantUpdate) => Response;
  testPbx?: (body?: unknown) => Response;
  testSmtp?: () => Response;
  /** What GET /api/tenants/:id/ai-notice answers. */
  notice?: AiNotice;
  preview?: (body: unknown) => Response;
} = {}) {
  const puts: TenantUpdate[] = [];
  const gets: string[] = [];
  server.use(
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", ({ params }) => {
      gets.push(String(params.id));
      return get ? get() : HttpResponse.json(tenant);
    }),
    http.put("/api/tenants/:id", async ({ request }) => {
      const body = (await request.json()) as TenantUpdate;
      puts.push(body);
      if (put) return put(body);
      const { ami_password: _password, ...changes } = body;
      return HttpResponse.json({ ...tenant, ...changes });
    }),
    http.post("/api/tenants/:id/test-pbx", async ({ request }) => {
      const body = await request.json().catch(() => null);
      return testPbx ? testPbx(body) : HttpResponse.json<PbxTestResult>({ ok: true, detail: "Pong" });
    }),
    http.post("/api/tenants/:id/test-smtp", () =>
      testSmtp ? testSmtp() : HttpResponse.json<SmtpTestResult>({ ok: true, detail: "SMTP connected" }),
    ),
    http.get("/api/tenants/:id/ai-notice", () => HttpResponse.json(notice)),
    // A super admin's Danger zone says how many backups keep a copy.
    http.get("/api/system/backups", () =>
      HttpResponse.json({ configured: true, last: null, next_run_at: null, keep: 14, copies: 3 }),
    ),
    http.post("/api/tenants/:id/ai-notice/preview", async ({ request }) => {
      const body = await request.json().catch(() => null);
      return preview ? preview(body) : new HttpResponse(WAV, { headers: { "Content-Type": "audio/wav" } });
    }),
  );
  return { puts, gets };
}

/** Opens one settings page (pages.ts: "/settings/<page>"), on organisation 7 for a super admin. */
function renderSettings({ me = makeMe("admin"), path, page = "receptionist" }: { me?: Me; path?: string; page?: string } = {}) {
  const defaultPath = me.role === "super_admin" ? `/settings/${page}?tenant_id=7` : `/settings/${page}`;
  return renderRoutes(routes, { me, path: path ?? defaultPath });
}

/** Goes to another settings page from the menu, as someone would. */
const openPage = async (user: UserEvent, label: string) => {
  const nav = screen.getByRole("navigation", { name: "Settings" });
  // Its group may be folded: open it first.
  const link = within(nav).getByRole("link", { name: label, hidden: true });
  const toggle = link.closest("[role=group]")?.querySelector<HTMLElement>("button[aria-expanded=false]");
  if (toggle) await user.click(toggle);
  await user.click(link);
  return screen.findByRole("heading", { level: 1, name: label });
};

const saveButton = () => screen.getByRole("button", { name: "Save changes" });
describe("SettingsPage: which organisation", () => {
  it("shows an admin their organisation read-only, with no active checkbox", async () => {
    const { gets } = mockTenantApi();
    renderSettings({ page: "phone-system" });

    expect(await screen.findByRole("heading", { level: 1, name: "Phone system" })).toBeInTheDocument();
    expect(screen.getByText("How Keevah connects to Acme Corp's PBX.")).toBeInTheDocument();
    expect(gets).toEqual(["7"]);
    const org = screen.getByRole("region", { name: "Organisation" });
    expect(within(org).getByText("Acme Corp")).toBeInTheDocument();
    expect(within(org).getByText("acme")).toBeInTheDocument();
    expect(within(org).getByText("Contact a platform administrator to rename your organisation.")).toBeInTheDocument();
    expect(within(org).queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Organisation is active" })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Show server status/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Organisations" })).not.toBeInTheDocument();
  });

  it("gives a super admin editable fields, the active checkbox and a way back", async () => {
    const { gets } = mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    renderSettings({ me: makeMe("super_admin"), path: "/settings/phone-system?tenant_id=9" });

    expect(await screen.findByLabelText("Organisation name")).toHaveValue("Globex");
    expect(gets).toEqual(["9"]);
    expect(screen.getByLabelText("Subdomain")).toHaveValue("acme");
    expect(screen.getByRole("checkbox", { name: "Organisation is active" })).toBeChecked();
    expect(screen.getByRole("link", { name: "Organisations", hidden: true })).toHaveAttribute(
      "href",
      "/settings/organisations",
    );
    expect(screen.getByRole("heading", { level: 1, name: "Phone system" })).toBeInTheDocument();
    expect(screen.getByText("How Keevah connects to Globex's PBX.")).toBeInTheDocument();
  });

  it.each(["/settings?tenant_id=abc", "/settings?tenant_id=0", "/settings?tenant_id=-3"])(
    "sends a super admin at %s to Organisations",
    async (path) => {
      mockTenantApi();
      renderSettings({ me: makeMe("super_admin"), path });
      expect(await screen.findByText("Organisations page")).toBeInTheDocument();
    },
  );

  it("starts a super admin at /settings on the organisations list", async () => {
    mockTenantApi();
    renderSettings({ me: makeMe("super_admin"), path: "/settings" });
    expect(await screen.findByText("Organisations page")).toBeInTheDocument();
  });

  it("starts an admin at /settings on Voice and greeting", async () => {
    mockTenantApi();
    const { router } = renderSettings({ path: "/settings" });
    expect(await screen.findByRole("heading", { level: 1, name: "Voice and greeting" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/receptionist");
  });

  it("opens the first organisation's Voice and greeting when none is chosen yet", async () => {
    const { gets } = mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { router } = renderSettings({ me: makeMe("super_admin"), path: "/settings/reception" });
    expect(await screen.findByRole("heading", { level: 1, name: "Voice and greeting" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/receptionist");
    expect(router.state.location.search).toBe("?tenant_id=9");
    expect(gets).toEqual(["9"]);
  });

  it("keeps a link's field when a super admin lands on the first organisation, and focuses it", async () => {
    mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { router } = renderSettings({ me: makeMe("super_admin"), path: "/settings/reception#call-ring_seconds" });
    await screen.findByRole("heading", { level: 1, name: "Call timing" });
    expect(router.state.location.pathname).toBe("/settings/call-timing");
    expect(router.state.location.search).toBe("?tenant_id=9");
    expect(router.state.location.hash).toBe("#call-ring_seconds");
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveFocus());
  });

  it("lets a super admin switch organisation from the Settings menu, staying on the page", async () => {
    const globex = makeTenant({ id: 9, name: "Globex" });
    mockTenantApi();
    server.use(http.get("/api/tenants", () => HttpResponse.json([makeTenant(), globex])));
    const { user, router } = renderSettings({ me: makeMe("super_admin"), page: "hours" });
    await screen.findByLabelText("Time zone");
    await user.selectOptions(screen.getAllByLabelText("Organisation")[0]!, "Globex");
    expect(router.state.location.pathname).toBe("/settings/hours");
    expect(router.state.location.search).toBe("?tenant_id=9");
  });

  it("names the chosen organisation once, on its plate, and offers only the others to switch to", async () => {
    mockTenantApi();
    const acme: BoardRow = {
      id: 7, name: "Acme Corp", is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
      open: true, hours_set: false, reopens: null, hours_today: [], calls_today: 0, call_times_today: [],
      last_call_at: null, live_calls: 0, ai_problems_24h: 0, failed_emails_24h: 0,
    };
    server.use(
      http.get("/api/tenants", () => HttpResponse.json([makeTenant(), makeTenant({ id: 9, name: "Globex" })])),
      http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-24T18:00:00", organisations: [acme] })),
    );
    const { user, router } = renderSettings({ me: makeMe("super_admin") });

    const [switcher] = await screen.findAllByRole("combobox", { name: "Switch organisation" });
    expect(screen.getAllByText("Sarah · Kore voice · Dubai").length).toBeGreaterThan(0);
    expect(within(switcher!).queryByRole("option", { name: "Acme Corp" })).not.toBeInTheDocument();
    await user.selectOptions(switcher!, "Globex");
    expect(router.state.location.search).toBe("?tenant_id=9");
  });

  it("shows not found with a link back to Organisations for a missing organisation", async () => {
    mockTenantApi({ get: () => HttpResponse.json({ detail: "Tenant not found" }, { status: 404 }) });
    renderSettings({ me: makeMe("super_admin"), path: "/settings?tenant_id=99" });

    expect(await screen.findByText("Organisation not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to organisations" })).toHaveAttribute("href", "/settings/organisations");
  });

  it("links an admin back to the overview when their organisation can't be loaded", async () => {
    mockTenantApi({ get: () => HttpResponse.json({ detail: "Tenant not found" }, { status: 404 }) });
    renderSettings();

    expect(await screen.findByRole("link", { name: "Back to overview" })).toHaveAttribute("href", "/");
  });

  it.each([
    ["#departments", "/settings/departments", "Departments", "departments"],
    ["#pbx", "/settings/phone-system", "Phone system", "pbx"],
    ["#notifications", "/settings/email-summaries", "Email summaries", "notifications"],
    ["#hours", "/settings/hours", "Opening hours", "hours"],
    ["#receptionist", "/settings/receptionist", "Voice and greeting", "receptionist"],
  ])("opens the old address's section %s on the page that has it, as the setup checklist links", async (hash, pathname, title, id) => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    mockTenantApi();
    const { router } = renderSettings({ path: `/settings/reception${hash}` });

    await screen.findByRole("heading", { level: 1, name: title });
    expect(router.state.location.pathname).toBe(pathname);
    expect(router.state.location.hash).toBe(hash);
    await waitFor(() => expect(scroll.mock.contexts.map((el) => (el as Element).id)).toContain(id));
  });

  it("sends the old address with no section to Voice and greeting, keeping the organisation", async () => {
    mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { router } = renderSettings({ me: makeMe("super_admin"), path: "/settings/reception?tenant_id=9" });

    await screen.findByRole("heading", { level: 1, name: "Voice and greeting" });
    expect(router.state.location.pathname).toBe("/settings/receptionist");
    expect(router.state.location.search).toBe("?tenant_id=9");
  });

  it("groups the menu by job, and puts every card on one page", async () => {
    mockTenantApi();
    const { user } = renderSettings();

    await screen.findByRole("heading", { level: 1, name: "Voice and greeting" });
    expect(screen.queryByRole("navigation", { name: "Settings sections" })).not.toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Settings" });
    for (const group of ["Organisation", "Receptionist", "Routing", "Alerts and records", "Access", "You"]) {
      expect(within(nav).getByRole("group", { name: group })).toBeInTheDocument();
    }
    expect(within(nav).queryByText("Platform")).not.toBeInTheDocument();
    // Every page, folded groups included.
    expect(within(nav).getAllByRole("link", { hidden: true }).map((a) => a.getAttribute("href"))).toEqual([
      "/settings/setup",
      "/settings/branding",
      "/settings/receptionist",
      "/settings/ai-notice",
      "/settings/knowledge",
      "/settings/appointments",
      "/settings/hours",
      "/settings/call-timing",
      "/settings/waiting-audio",
      "/settings/departments",
      "/settings/staff",
      "/settings/dial-out",
      "/settings/contacts",
      "/settings/blocked-numbers",
      "/settings/email-summaries",
      "/settings/retention",
      "/settings/usage",
      "/settings/members",
      "/settings/roles",
      "/settings/phone-system",
      "/settings/webhooks",
      "/settings/api-tokens",
      "/settings/caller-data",
      "/account",
    ]);
    expect(within(nav).getByRole("link", { name: "Voice and greeting" })).toHaveAttribute("aria-current", "page");

    // Each card is on exactly one page, and every page of the form has its cards.
    const cards: Record<string, string[]> = {
      "Voice and greeting": ["receptionist"],
      "AI notice": ["notice"],
      "Opening hours": ["hours"],
      "Call timing": ["call-handling"],
      "Waiting audio": ["waiting-audio"],
      Departments: ["departments", "fallback", "department-waiting"],
      "Staff directory": ["staff"],
      "Dialling out": ["dial-out"],
      "Email summaries": ["notifications", "report-attachments"],
      "Data retention": ["retention"],
      "Phone system": ["organisation", "pbx"],
    };
    const all = Object.values(cards).flat();
    for (const [label, ids] of Object.entries(cards)) {
      if (label !== "Voice and greeting") await openPage(user, label);
      expect(screen.getByRole("form", { name: label })).toBeInTheDocument();
      for (const id of all) {
        if (ids.includes(id)) expect(document.getElementById(id)).toBeInTheDocument();
        else expect(document.getElementById(id)).not.toBeInTheDocument();
      }
    }
  });
});

describe("SettingsPage: saving", () => {
  it("never sends an admin's name, subdomain or status, nor a blank password", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "phone-system" });

    const host = await screen.findByLabelText("PBX host / IP");
    await user.clear(host);
    await user.type(host, " pbx.acme.test ");
    await user.click(saveButton());

    expect(await screen.findByText(SAVED)).toBeInTheDocument();
    expect(puts).toHaveLength(1);
    expect(puts[0]).toEqual({
      pbx_host: "pbx.acme.test",
      pbx_port: 5038,
      ami_username: "aiuser",
      ai_persona_prompt: "You are the receptionist for Acme Corp.",
      ai_voice: "Aoede",
      receptionist_name: "",
      ai_notice_enabled: true,
      noise_reduction: true,
      english_summaries: true,
      frustration_detection: true,
      frustration_action: "offer",
      time_zone: "UTC",
      opening_hours: null,
      retention_days: null,
      ring_seconds: 25,
      max_call_minutes: 30,
      silence_prompt_seconds: 15,
      silence_hangup_seconds: 30,
      wait_amber_seconds: 30,
      wait_red_seconds: 60,
      dial_out_enabled: false,
      allow_live_transfer: false,
      press_zero_enabled: false,
      return_calls_enabled: false,
      return_calls_window_hours: 48,
      meetings_enabled: false,
      meetings_max_people: 6,
      meetings_notes_minutes: 60,
      call_recording_enabled: false,
      call_recording_keep_days: null,
      call_recording_excluded_departments: [],
      call_recording_in_backups: true,
      ai_fallback_extension: "100",
      notification_email: null,
      email_trigger: "all",
      email_include_transcript: false,
      report_attachment_domains: [],
      department_extensions: { billing: "1001", support: "1002" },
      department_options: {},
      staff_directory: [],
      staff_extension_length: null,
      staff_strip_prefixes: [],
      staff_match_caller_name: false,
      waiting_audio: { default: { source: "tone", track: null, file_id: null, messages: [], message_every: 45 }, departments: {} },
    });
    // Nor the wiring (super admins only), nor an unchanged notice wording.
    for (const key of [
      "name", "subdomain", "is_active", "show_server_status", "appointments_enabled", "branding_allowed", "ami_password", "smtp_host", "smtp_password",
      "asterisk_trunk", "asterisk_context", "ai_notice_template",
    ])
      expect(puts[0]).not.toHaveProperty(key);
  });

  it("saves the receptionist's name and refuses anything that isn't a plain name", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    const name = await screen.findByLabelText("Receptionist name");
    await user.type(name, "R2D2");
    await user.click(saveButton());
    expect(await screen.findByText(/Use a plain name/)).toBeInTheDocument();
    expect(puts).toHaveLength(0);

    await user.clear(name);
    await user.type(name, "Sarah");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ receptionist_name: "Sarah" });
  });

  it("sets a time zone and weekly opening hours", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "hours" });

    await user.selectOptions(await screen.findByLabelText("Time zone"), "Asia/Dubai");
    expect(screen.getByText(/Always open/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Set opening hours" }));
    // Mon-Fri 09:00-18:00 to start with; make it a Dubai week: Sunday on, Friday off.
    await user.click(screen.getByRole("checkbox", { name: "Open on Sunday" }));
    await user.click(screen.getByRole("checkbox", { name: "Open on Friday" }));
    fireEvent.change(screen.getByLabelText("Thursday closes"), { target: { value: "17:00" } });
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({
      time_zone: "Asia/Dubai",
      opening_hours: {
        sun: [["09:00", "18:00"]], mon: [["09:00", "18:00"]], tue: [["09:00", "18:00"]],
        wed: [["09:00", "18:00"]], thu: [["09:00", "17:00"]], fri: [], sat: [],
      },
    });
  });

  it("moves the dashboard's clock to a new time zone once it is saved", async () => {
    mockTenantApi();
    let meRequests = 0;
    server.use(
      http.get("/auth/me", () => {
        meRequests += 1;
        return HttpResponse.json(makeMe("admin", { time_zone: "Asia/Dubai" }));
      }),
    );
    const { user } = renderSettings({ page: "hours" });

    await user.selectOptions(await screen.findByLabelText("Time zone"), "Asia/Dubai");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    await waitFor(() => expect(meRequests).toBe(1));
  });

  it("keeps call history forever until an admin picks a period, and warns before old calls are deleted", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "retention" });

    const period = await screen.findByLabelText("Keep call history for");
    expect(period).toHaveValue("");
    expect(screen.queryByText(/can't be recovered/)).not.toBeInTheDocument();
    await user.selectOptions(period, "90 days");
    expect(screen.getByText(/calls older than 90 days are deleted within the hour/)).toBeInTheDocument();
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ retention_days: 90 });
  });

  it("only warns when the new period is shorter, and sends no period for forever", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ retention_days: 45 }) });
    const { user } = renderSettings({ page: "retention" });

    const period = await screen.findByLabelText("Keep call history for");
    expect(period).toHaveValue("45"); // set through the API, so it's offered alongside the presets
    expect(within(period).getByRole("option", { name: "45 days" })).toBeInTheDocument();
    await user.selectOptions(period, "1 year");
    expect(screen.queryByText(/can't be recovered/)).not.toBeInTheDocument();
    await user.selectOptions(period, "30 days");
    expect(screen.getByText(/can't be recovered/)).toBeInTheDocument();
    await user.selectOptions(period, "Forever");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ retention_days: null });
  });

  it("sends call summaries to the organisation's own address, for the calls it chooses", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "email-summaries" });

    await user.type(await screen.findByLabelText("Send call summaries to"), "front-desk@acme.example.com");
    await user.selectOptions(screen.getByLabelText("Which calls"), "Only calls that need a follow-up");
    expect(screen.getByRole("button", { name: "Send a test email" })).toBeDisabled(); // not saved yet
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ notification_email: "front-desk@acme.example.com", email_trigger: "action_required" });
  });

  it("sends a test email to the saved address and says how it went", async () => {
    mockTenantApi({
      tenant: makeTenant({ notification_email: "front-desk@acme.example.com" }),
      testSmtp: () => HttpResponse.json<SmtpTestResult>({ ok: false, detail: "No email server is set up." }),
    });
    const { user } = renderSettings({ page: "email-summaries" });

    const send = await screen.findByRole("button", { name: "Send a test email" });
    expect(send).toHaveAccessibleDescription("Goes to front-desk@acme.example.com.");
    await user.click(send);
    expect(await screen.findByText("The test email wasn't sent: No email server is set up.")).toBeInTheDocument();
  });

  it("changes call handling and refuses timings callers couldn't live with", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "call-timing" });

    const ring = await screen.findByLabelText("Ring a person for");
    expect(ring).toHaveValue("25");
    await user.clear(ring);
    await user.type(ring, "5");
    await user.click(saveButton());
    expect(await screen.findByText("Enter a whole number from 10 to 120.")).toBeInTheDocument();
    expect(puts).toEqual([]);

    await user.clear(ring);
    await user.type(ring, "40");
    await user.clear(screen.getByLabelText("Check on a silent caller after"));
    await user.type(screen.getByLabelText("Check on a silent caller after"), "20");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ ring_seconds: 40, silence_prompt_seconds: 20, max_call_minutes: 30 });
  });

  it("refuses a day that closes before it opens", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "hours" });

    await user.click(await screen.findByRole("checkbox", { name: "Set opening hours" }));
    fireEvent.change(screen.getByLabelText("Monday closes"), { target: { value: "08:00" } });
    await user.click(saveButton());

    expect(await screen.findByText("Monday must open before it closes.")).toBeInTheDocument();
    expect(puts).toHaveLength(0);
  });

  it("shows saved hours, including closed days", async () => {
    mockTenantApi({
      tenant: makeTenant({ time_zone: "Asia/Dubai", opening_hours: { sun: [["08:30", "17:30"]], fri: [] } }),
    });
    renderSettings({ page: "hours" });

    expect(await screen.findByLabelText("Time zone")).toHaveValue("Asia/Dubai");
    expect(screen.getByRole("checkbox", { name: "Set opening hours" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Open on Sunday" })).toBeChecked();
    expect(screen.getByLabelText("Sunday opens")).toHaveValue("08:30");
    expect(screen.getByRole("checkbox", { name: "Open on Friday" })).not.toBeChecked();
  });

  it("lets an admin switch background-noise reduction off and saves it", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    const toggle = await screen.findByRole("checkbox", { name: "Reduce background noise on callers' audio" });
    expect(toggle).toBeChecked();
    await user.click(toggle);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ noise_reduction: false });
  });

  it("writes call summaries in English by default, and saves turning that off (#54)", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    const toggle = await screen.findByRole("checkbox", { name: "Write call summaries in English" });
    expect(toggle).toBeChecked();
    expect(toggle).toHaveAccessibleDescription("The transcript stays in the language the caller spoke.");
    await user.click(toggle);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ english_summaries: false });
  });

  it("notices frustrated callers by default, and saves putting them through automatically (issue #42)", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    expect(await screen.findByRole("checkbox", { name: "Notice frustrated callers" })).toBeChecked();
    const action = screen.getByLabelText("What the receptionist does then");
    expect(action).toHaveValue("offer");
    await user.selectOptions(action, "transfer");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ frustration_detection: true, frustration_action: "transfer" });
  });

  it("hides what the receptionist does once noticing frustrated callers is off", async () => {
    mockTenantApi();
    const { user } = renderSettings();
    await user.click(await screen.findByRole("checkbox", { name: "Notice frustrated callers" }));
    expect(screen.queryByLabelText("What the receptionist does then")).not.toBeInTheDocument();
  });

  it("sends a typed password, then clears the field after saving", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "phone-system" });

    const password = await screen.findByLabelText("AMI password");
    expect(password).toHaveAttribute("placeholder", "Leave blank to keep the current password");
    await user.type(password, "s3cret pass");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ ami_password: "s3cret pass" });
    expect(password).toHaveValue("");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
  });

  it("sends a super admin's organisation fields, lowercasing the subdomain as it's typed", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "phone-system", me: makeMe("super_admin") });

    const subdomain = await screen.findByLabelText("Subdomain");
    await user.clear(subdomain);
    await user.type(subdomain, "Acme-HQ");
    expect(subdomain).toHaveValue("acme-hq");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ name: "Acme Corp", subdomain: "acme-hq", is_active: true });
  });

  it("lets callers press 0 only once turned on, off at first", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });
    const box = await screen.findByRole("checkbox", { name: "Let callers press 0 to reach a person" });
    expect(box).not.toBeChecked();
    await user.click(box);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ press_zero_enabled: true });
  });

  it("lets staff send live calls to the fallback once turned on, off at first", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    const box = await screen.findByRole("checkbox", { name: "Let staff send live calls to the fallback" });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/connected once someone answers extension 100\. If nobody does/);
    await user.click(box);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ allow_live_transfer: true });
  });

  it("sits the save bar above the phone chrome through --phone-bottom, which is 0 where there is none", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });
    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "9");
    const bar = screen.getByText("You have unsaved changes").closest(".sticky")!;
    expect(bar.className).toContain("bottom-[var(--phone-bottom,0px)]");
  });

  it("shows the save bar only while there are changes, and Discard restores the saved values", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    const fallback = await screen.findByRole("textbox", { name: "Fallback extension" });
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();

    await user.type(fallback, "9");
    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(fallback).toHaveValue("100");
    expect(screen.getAllByRole("textbox", { name: "Department name" }).map((i) => (i as HTMLInputElement).value)).toEqual([
      "billing",
      "support",
    ]);
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Departments" })).toHaveFocus();
  });

  it("shows a 422 for pbx_port under the port field and focuses it", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "pbx_port"], msg: "Input should be less than or equal to 65535", type: "x" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ page: "phone-system" });

    const port = await screen.findByLabelText("AMI port");
    await user.clear(port);
    await user.type(port, "7777");
    await user.click(saveButton());

    expect(await screen.findByText("Input should be less than or equal to 65535")).toBeInTheDocument();
    expect(port).toHaveAttribute("aria-invalid", "true");
    expect(port).toHaveAccessibleDescription(/less than or equal to 65535/);
    expect(port).toHaveFocus();
    expect(screen.queryByText(SAVED)).not.toBeInTheDocument();
  });

  it("puts a 422 for a department on that row's extension", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "department_extensions", "support"], msg: "String should match pattern", type: "x" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ page: "departments" });

    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "1");
    await user.click(saveButton());

    const extension = screen.getAllByRole("textbox", { name: "Extension" })[1]!;
    await waitFor(() => expect(extension).toHaveAccessibleDescription("String should match pattern"));
    expect(extension).toHaveFocus();
  });

  it("shows a subdomain conflict (409) on the subdomain field", async () => {
    mockTenantApi({ put: () => HttpResponse.json({ detail: "Subdomain already in use" }, { status: 409 }) });
    const { user } = renderSettings({ page: "phone-system", me: makeMe("super_admin") });

    const subdomain = await screen.findByLabelText("Subdomain");
    await user.clear(subdomain);
    await user.type(subdomain, "globex");
    await user.click(saveButton());

    expect(await screen.findByText("That subdomain is already in use.")).toBeInTheDocument();
    expect(subdomain).toHaveAttribute("aria-invalid", "true");
    expect(subdomain).toHaveFocus();
  });

  it("shows any other failure at the top of the form and keeps the edits", async () => {
    mockTenantApi({ put: () => HttpResponse.json({}, { status: 500 }) });
    const { user } = renderSettings({ page: "departments" });

    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "1");
    await user.click(saveButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your changes weren't saved");
    expect(alert).toHaveTextContent("The server hit a problem. Try again in a moment.");
    expect(screen.getByRole("textbox", { name: "Fallback extension" })).toHaveValue("1001");
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();
  });

  it("blocks the save on client-side errors and focuses the first one", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "phone-system" });

    const host = await screen.findByLabelText("PBX host / IP");
    const port = screen.getByLabelText("AMI port");
    await user.clear(host);
    await user.clear(port);
    await user.type(port, "0");
    await user.click(saveButton());

    expect(await screen.findByText("Enter the PBX host name or IP address.")).toBeInTheDocument();
    expect(port).toHaveAttribute("aria-invalid", "true");
    expect(host).toHaveFocus();
    expect(puts).toHaveLength(0);
    // Everything on this page: no word about other pages.
    expect(screen.queryByText(/on another page/)).not.toBeInTheDocument();
  });

  it("names the other page, with a link, when a setting there blocks the save", async () => {
    // Saved before the rules were tightened: the fallback extension (on Departments) no longer passes.
    const { puts } = mockTenantApi({ tenant: makeTenant({ ai_fallback_extension: "x" }) });
    const { user } = renderSettings({ page: "phone-system" });

    const host = await screen.findByLabelText("PBX host / IP");
    await user.type(host, "1");
    await user.click(saveButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your changes weren't saved");
    expect(alert).toHaveTextContent("A setting on another page needs fixing first: Departments.");
    expect(within(alert).getByRole("link", { name: "Departments" })).toHaveAttribute("href", "/settings/departments");
    expect(puts).toHaveLength(0);
    expect(host).toHaveValue("10.0.0.51");
  });

  it("names the other page when the server refuses a setting that's there", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "ring_seconds"], msg: "Input should be less than or equal to 120", type: "x" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "hours" });

    await user.selectOptions(await screen.findByLabelText("Time zone"), "Asia/Dubai");
    await user.click(saveButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("A setting on another page needs fixing first: Call timing.");
    expect(within(alert).getByRole("link", { name: "Call timing" })).toHaveAttribute(
      "href",
      "/settings/call-timing?tenant_id=7",
    );
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();
  });

  it("asks before leaving with unsaved changes", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "phone-system", me: makeMe("super_admin") });

    await user.type(await screen.findByLabelText("AMI username"), "2");
    await user.click(screen.getByRole("button", { name: "Platform" }));
    await user.click(screen.getByRole("link", { name: "Organisations" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Discard unsaved changes?" });
    await user.click(within(dialog).getByRole("button", { name: "Keep editing" }));

    expect(screen.getByLabelText("AMI username")).toHaveValue("aiuser2");
    expect(screen.queryByText("Organisations page")).not.toBeInTheDocument();
  });
});

describe("SettingsPage: organisation status", () => {
  it("asks before deactivating; Cancel keeps it active", async () => {
    mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const active = await screen.findByRole("checkbox", { name: "Organisation is active" });
    expect(active).toHaveAccessibleDescription("Inactive organisations can't sign in or take calls.");
    await user.click(active);

    const dialog = await screen.findByRole("alertdialog", { name: "Deactivate Acme Corp?" });
    expect(dialog).toHaveTextContent("Everyone in this organisation is signed out");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(active).toBeChecked();
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
  });

  it("unticks and saves is_active: false once confirmed", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const active = await screen.findByRole("checkbox", { name: "Organisation is active" });
    await user.click(active);
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Deactivate" }));
    expect(active).not.toBeChecked();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ is_active: false });
  });
});

describe("SettingsPage: server status on the dashboard", () => {
  it("the super admin can show server status on an organisation's dashboard", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const show = await screen.findByRole("checkbox", { name: "Show server status on this organisation's dashboard" });
    expect(show).not.toBeChecked();
    expect(show).toHaveAccessibleDescription(
      "Its admins and viewers see whether calls are being answered and their own problems, never other organisations' or the server's details.",
    );
    await user.click(show);
    expect(show).toBeChecked();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ show_server_status: true });
  });

  it("shows the switch ticked when it is already on", async () => {
    mockTenantApi({ tenant: makeTenant({ show_server_status: true }) });
    renderSettings({ me: makeMe("super_admin"), page: "phone-system" });
    expect(await screen.findByRole("checkbox", { name: /Show server status/ })).toBeChecked();
  });
});

describe("SettingsPage: Appointments for this organisation", () => {
  it("the operator can switch Appointments off for an organisation", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const box = await screen.findByRole("checkbox", { name: "Appointments for this organisation" });
    expect(box).toBeChecked();
    await user.click(box);
    expect(box).not.toBeChecked();
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ appointments_enabled: false });
  });

  it("an organisation admin does not see it", async () => {
    mockTenantApi();
    renderSettings({ page: "phone-system" });
    await screen.findByLabelText("PBX host / IP");
    expect(screen.queryByRole("checkbox", { name: "Appointments for this organisation" })).not.toBeInTheDocument();
  });
});

describe("SettingsPage: PBX connection test", () => {
  it("allows testing saved connection when clean and draft edits when dirty", async () => {
    let capturedBody: unknown = undefined;
    mockTenantApi({
      testPbx: (body) => {
        capturedBody = body;
        return HttpResponse.json({ ok: true, detail: "Pong" });
      },
    });
    const { user } = renderSettings({ page: "phone-system" });

    const test = await screen.findByRole("button", { name: "Test connection" });
    expect(test).toBeEnabled();
    expect(test).toHaveAccessibleDescription("Tests the saved connection: AMI login and a ping.");

    await user.click(test);
    expect(capturedBody).toBeNull();

    await user.type(screen.getByLabelText("PBX host / IP"), "1");
    expect(test).toBeEnabled();
    expect(test).toHaveAccessibleDescription("Tests what you've typed, without saving it.");

    await user.click(test);
    expect(capturedBody).toMatchObject({
      pbx_host: "10.0.0.51",
      pbx_port: 5038,
      ami_username: "aiuser",
    });

    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(test).toBeEnabled();
    expect(test).toHaveAccessibleDescription("Tests the saved connection: AMI login and a ping.");
  });

  it("validates draft fields before sending draft test request", async () => {
    let called = false;
    mockTenantApi({
      testPbx: () => {
        called = true;
        return HttpResponse.json({ ok: true, detail: "Pong" });
      },
    });
    const { user } = renderSettings({ page: "phone-system" });

    const hostInput = await screen.findByLabelText("PBX host / IP");
    await user.clear(hostInput);
    const test = screen.getByRole("button", { name: "Test connection" });
    await user.click(test);

    expect(called).toBe(false);
    expect(await screen.findByText("Enter the PBX host name or IP address.")).toBeInTheDocument();
  });

  it("announces success and failure results", async () => {
    let result: PbxTestResult = { ok: true, detail: "Pong" };
    mockTenantApi({ testPbx: () => HttpResponse.json(result) });
    const { user } = renderSettings({ page: "phone-system" });

    const test = await screen.findByRole("button", { name: "Test connection" });
    await user.click(test);
    const ok = await screen.findByText("Connected — AMI login and ping succeeded.");
    expect(ok.closest("[role=status]")).toBeInTheDocument();

    result = { ok: false, detail: "Authentication failed" };
    await user.click(test);
    const failed = await screen.findByText("Connection failed: Authentication failed");
    expect(failed.closest("[role=status]")).toBeInTheDocument();
    expect(screen.queryByText("Connected — AMI login and ping succeeded.")).not.toBeInTheDocument();
  });

  it("explains the rate limit on a 429", async () => {
    mockTenantApi({ testPbx: () => HttpResponse.json({ detail: "Rate limit exceeded" }, { status: 429 }) });
    const { user } = renderSettings({ page: "phone-system" });

    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("Too many tests. Wait a minute and try again.")).toBeInTheDocument();
  });
});

describe("SettingsPage: departments", () => {
  it("normalises a new department name on blur and focuses the new row", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    const name = screen.getAllByRole("textbox", { name: "Department name" })[2]!;
    expect(name).toHaveFocus();
    expect(screen.getByRole("button", { name: "Remove department 3" })).toBeInTheDocument();

    await user.type(name, "  Sales Team ");
    await user.tab();
    expect(name).toHaveValue("sales_team");
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[2]!, "1003");
    expect(screen.getByRole("button", { name: "Remove sales_team" })).toBeInTheDocument();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ billing: "1001", support: "1002", sales_team: "1003" });
  });

  it("blocks saving a duplicate name with an error on the duplicate row", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    const name = screen.getAllByRole("textbox", { name: "Department name" })[2]!;
    await user.type(name, "Billing");
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[2]!, "1003");
    await user.click(saveButton());

    expect(await screen.findByText('"billing" is already in the list. Use each name once.')).toBeInTheDocument();
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveAccessibleDescription(/already in the list/);
    expect(name).toHaveFocus();
    expect(screen.getAllByRole("textbox", { name: "Department name" })[0]).toHaveAttribute("aria-invalid", "false");
    expect(puts).toHaveLength(0);
  });

  it("ignores fully blank rows when saving", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ billing: "1001", support: "1002" });
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);
  });

  it("asks before removing a saved department but not a new blank row", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    await user.click(screen.getByRole("button", { name: "Remove department 3" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove billing?" });
    expect(dialog).toHaveTextContent("Callers asking for billing will go to the fallback extension.");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);
  });

  it("shows the empty state when there are no departments", async () => {
    mockTenantApi({ tenant: makeTenant({ department_extensions: {} }) });
    renderSettings({ page: "departments" });

    expect(
      await screen.findByText("No departments yet. Callers who ask for a team go to the fallback extension."),
    ).toBeInTheDocument();
  });

  it("disables Add department at 50 rows", async () => {
    const fifty = Object.fromEntries(Array.from({ length: 50 }, (_, i) => [`team_${i}`, String(1000 + i)]));
    mockTenantApi({ tenant: makeTenant({ department_extensions: fifty }) });
    renderSettings({ page: "departments" });

    const add = await screen.findByRole("button", { name: "Add department" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription("You've reached the limit of 50 departments.");
  });
});

describe("SettingsPage: staff", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: "billing", email: null };
  const SAM = { name: "Sam Lee", extension: "1024", department: "support", email: null };
  const staffSection = () => screen.findByRole("region", { name: "Staff directory" });
  /** The Department select on the staff row whose name field holds `name`. */
  const departmentOf = async (name: string) => {
    const staff = await staffSection();
    const input = await waitFor(() => {
      const found = within(staff)
        .getAllByRole("textbox", { name: "Name" })
        .find((el) => (el as HTMLInputElement).value === name);
      expect(found).toBeDefined();
      return found!;
    });
    return within(input.closest("li")!).getByRole("combobox", { name: "Department" });
  };
  const optionsOf = (select: HTMLElement) => within(select).getAllByRole("option").map((o) => o.textContent);
  /** The Departments row's name field that holds `name`. */
  const departmentName = async (name: string) => {
    const departments = await screen.findByRole("region", { name: "Departments" });
    return within(departments)
      .getAllByRole("textbox", { name: "Department name" })
      .find((el) => (el as HTMLInputElement).value === name)!;
  };

  it("has the Staff directory and Staff recognition cards on its page", async () => {
    mockTenantApi();
    renderSettings({ page: "staff" });

    expect(await screen.findByRole("heading", { level: 1, name: "Staff directory" })).toBeInTheDocument();
    const staff = await staffSection();
    // The lead card shares the page's title, so the page heading names it; the second card has its own.
    expect(staff).toHaveAccessibleName("Staff directory");
    expect(within(staff).queryByRole("heading", { name: "Staff directory" })).not.toBeInTheDocument();
    const recognition = screen.getByRole("region", { name: "Staff recognition" });
    expect(within(recognition).getByRole("heading", { name: "Staff recognition" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Departments" })).not.toBeInTheDocument();
  });

  it("warns about extensions that are missing, the wrong length or shared", async () => {
    const SHARED = { name: "Sara Khan", extension: "1023", department: null };
    const SHORT = { name: "Ali Noor", extension: "102", department: null };
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM, SHARED, SHORT], staff_extension_length: 4 }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    const warnings = await within(staff).findByText("Check these extensions");
    const box = warnings.closest("div")!;
    expect(box).toHaveTextContent("John Smith and Sara Khan share extension 1023, so the receptionist asks which of them is calling.");
    expect(box).toHaveTextContent("Ali Noor's extension 102 isn't 4 digits, the extension length under Staff recognition.");
    expect(box).not.toHaveTextContent("Sam Lee");

    // Emptying an extension says so too (and the form won't save it).
    const extensions = within(staff).getAllByRole("textbox", { name: "Extension" });
    await user.clear(extensions[1]!);
    expect(box).toHaveTextContent("Sam Lee has no extension, so they can't be recognised when they call in.");
  });

  it("shows no warnings for a list that's fine", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM] }) });
    renderSettings({ page: "staff" });

    await staffSection();
    expect(screen.queryByText("Check these extensions")).not.toBeInTheDocument();
  });

  it("saves the recognition settings, prefixes as digits", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });

    const recognition = await screen.findByRole("region", { name: "Staff recognition" });
    await user.type(within(recognition).getByRole("textbox", { name: /Extension length/ }), "4");
    await user.type(within(recognition).getByRole("textbox", { name: /Prefixes to take off/ }), "9, +971 4-234, 9");
    await user.click(within(recognition).getByRole("checkbox", { name: "Recognise staff by the caller ID name" }));
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({
      staff_extension_length: 4,
      staff_strip_prefixes: ["9", "9714234"],
      staff_match_caller_name: true,
    });
  });

  it("refuses a bad extension length or prefix before saving", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "staff" });

    const recognition = await screen.findByRole("region", { name: "Staff recognition" });
    await user.type(within(recognition).getByRole("textbox", { name: /Extension length/ }), "1");
    await user.type(within(recognition).getByRole("textbox", { name: /Prefixes to take off/ }), "9a");
    await user.click(saveButton());
    expect(await within(recognition).findByText("Enter a whole number from 2 to 10, or leave it empty.")).toBeInTheDocument();
    expect(within(recognition).getByText("Use digits only, up to 15 in each, with a comma between them.")).toBeInTheDocument();
    expect(puts).toHaveLength(0);
  });

  it("tests a caller ID against the list as it is on the form", async () => {
    const tests: unknown[] = [];
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    server.use(
      http.post("/api/tenants/:id/staff-recognition/test", async ({ request }) => {
        tests.push(await request.json());
        return HttpResponse.json({ status: "recognised", names: ["John Smith"], rule: "prefix", digits: "91023" });
      }),
    );
    const { user } = renderSettings({ page: "staff" });

    const recognition = await screen.findByRole("region", { name: "Staff recognition" });
    await user.type(within(recognition).getByRole("textbox", { name: /Prefixes to take off/ }), "9");
    const callerId = within(recognition).getByRole("textbox", { name: "Caller ID" });
    await user.type(callerId, "sip:91023@pbx{Enter}");
    expect(await within(recognition).findByRole("status")).toHaveTextContent(
      "Recognised as John Smith (their extension, after a prefix). Read as 91023.",
    );
    expect(tests).toEqual([
      {
        caller_id: "sip:91023@pbx",
        caller_name: null,
        staff_directory: [{ name: "John Smith", extension: "1023", department: "billing", email: null }],
        staff_extension_length: null,
        staff_strip_prefixes: ["9"],
        staff_match_caller_name: false,
      },
    ]);
  });

  it("says when a caller ID isn't recognised, or is shared", async () => {
    mockTenantApi();
    let answer = { status: "not_recognised", names: [] as string[], rule: null as string | null, digits: "0501234567" };
    server.use(http.post("/api/tenants/:id/staff-recognition/test", () => HttpResponse.json(answer)));
    const { user } = renderSettings({ page: "staff" });

    const recognition = await screen.findByRole("region", { name: "Staff recognition" });
    await user.type(within(recognition).getByRole("textbox", { name: "Caller ID" }), "050 123 4567");
    await user.click(within(recognition).getByRole("button", { name: "Test" }));
    expect(await within(recognition).findByText(/^Not recognised: the receptionist answers as for an outside caller\./)).toBeInTheDocument();

    answer = { status: "ambiguous", names: ["John Smith", "Sam Lee"], rule: "extension", digits: "1023" };
    await user.click(within(recognition).getByRole("button", { name: "Test" }));
    expect(
      await within(recognition).findByText("Shared by John Smith and Sam Lee: the receptionist asks which of them is calling."),
    ).toBeInTheDocument();
  });

  it("adds a person and saves them, tidying the name", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    expect(within(staff).getByText(/^No staff yet\./)).toBeInTheDocument();
    await user.click(within(staff).getByRole("button", { name: "Add person" }));
    const name = within(staff).getByRole("textbox", { name: "Name" });
    expect(name).toHaveFocus();
    expect(within(staff).getByRole("button", { name: "Remove person 1" })).toBeInTheDocument();

    await user.type(name, "  John   Smith ");
    await user.type(within(staff).getByRole("textbox", { name: "Extension" }), "1023");
    expect(name).toHaveValue("John Smith");
    await user.selectOptions(within(staff).getByRole("combobox", { name: "Department" }), "Billing");
    expect(within(staff).getByRole("button", { name: "Remove John Smith" })).toBeInTheDocument();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([JOHN]);
  });

  it("removes a person without asking, and moves focus to Add person", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });

    await departmentOf("John Smith");
    await user.click(screen.getByRole("button", { name: "Remove John Smith" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add person" })).toHaveFocus();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([]);
  });

  it("offers the organisation's departments, and None, and a department once it is saved", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [{ ...JOHN, department: null }] }) });
    const { user } = renderSettings({ page: "staff" });

    const select = await departmentOf("John Smith");
    expect(select).toHaveDisplayValue("None");
    expect(optionsOf(select)).toEqual(["None", "Billing", "Support"]);

    await openPage(user, "Departments");
    await user.click(await screen.findByRole("button", { name: "Add department" }));
    await user.type(screen.getAllByRole("textbox", { name: "Department name" })[2]!, "Sales Team");
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[2]!, "1003");
    await user.click(saveButton());
    await screen.findByText(SAVED);

    await openPage(user, "Staff directory");
    expect(optionsOf(await departmentOf("John Smith"))).toEqual(["None", "Billing", "Support", "Sales team"]);
  });

  it("moves people with a renamed department", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "departments" });

    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "Accounts");
    await user.tab();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ accounts: "1001", support: "1002" });
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }]);

    await openPage(user, "Staff directory");
    expect(await departmentOf("John Smith")).toHaveDisplayValue("Accounts");
  });

  it("moves them when the rename is saved with Enter", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "departments" });

    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "accounts{Enter}");

    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }]);
  });

  it("keeps people where they are while a renamed department clashes with another", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM] }) });
    const { user } = renderSettings({ page: "departments" });

    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "support");
    await user.tab();
    await user.clear(billing);
    await user.type(billing, "accounts");
    await user.tab();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    // John followed billing to accounts; Sam was never moved to the clashing name and back.
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }, SAM]);
  });

  it("asks before removing a department people are in, and leaves them without one", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "departments" });

    await departmentName("billing");
    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    let dialog = await screen.findByRole("alertdialog", { name: "Remove billing?" });
    expect(dialog).toHaveTextContent("Callers asking for billing will go to the fallback extension.");
    expect(dialog).toHaveTextContent("1 person in billing will have no department.");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    dialog = await screen.findByRole("alertdialog", { name: "Remove billing?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ support: "1002" });
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: null }]);

    await openPage(user, "Staff directory");
    expect(await departmentOf("John Smith")).toHaveDisplayValue("None");
  });

  it("asks before removing a new department people are in", async () => {
    // People already in "sales", which isn't one of the saved departments yet.
    mockTenantApi({
      tenant: makeTenant({ staff_directory: [{ ...JOHN, department: "sales" }, { ...SAM, department: "sales" }] }),
    });
    const { user } = renderSettings({ page: "departments" });

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    await user.type(screen.getAllByRole("textbox", { name: "Department name" })[2]!, "sales");
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[2]!, "1003");

    await user.click(screen.getByRole("button", { name: "Remove sales" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove sales?" });
    expect(dialog).toHaveTextContent("2 people in sales will have no department.");
    expect(dialog).not.toHaveTextContent("fallback extension");
  });

  it("marks a duplicate name on the later row", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await departmentOf("John Smith");
    await user.click(within(staff).getByRole("button", { name: "Add person" }));
    const name = within(staff).getAllByRole("textbox", { name: "Name" })[1]!;
    await user.type(name, "john  smith");
    await user.type(within(staff).getAllByRole("textbox", { name: "Extension" })[1]!, "1025");
    await user.click(saveButton());

    expect(await screen.findByText("There's already someone called john smith.")).toBeInTheDocument();
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveAccessibleDescription("There's already someone called john smith.");
    expect(name).toHaveFocus();
    expect(within(staff).getAllByRole("textbox", { name: "Name" })[0]).toHaveAttribute("aria-invalid", "false");
    expect(puts).toHaveLength(0);
  });

  it("puts the server's staff problem on the row it's about", async () => {
    const message = "There's no department called sales.";
    mockTenantApi({
      tenant: makeTenant({ staff_directory: [{ ...JOHN, department: "sales" }] }),
      put: () => HttpResponse.json({ detail: message }, { status: 422 }),
    });
    const { user } = renderSettings({ page: "staff" });

    const select = await departmentOf("John Smith");
    expect(select).toHaveDisplayValue("Sales");
    const staff = await staffSection();
    await user.type(within(staff).getByRole("textbox", { name: "Extension" }), "1");
    await user.click(saveButton());

    await waitFor(() => expect(select).toHaveAccessibleDescription(message));
    expect(select).toHaveAttribute("aria-invalid", "true");
    expect(select).toHaveFocus();
    expect(screen.queryByText("Your changes weren't saved")).not.toBeInTheDocument();
  });

  it("stops adding at 200 people", async () => {
    // Names are letters only: "Person Aa" to "Person Hr".
    const letters = (i: number) => String.fromCharCode(65 + Math.floor(i / 26), 97 + (i % 26));
    const people = Array.from({ length: 200 }, (_, i) => ({ name: `Person ${letters(i)}`, extension: String(2000 + i), department: null }));
    mockTenantApi({ tenant: makeTenant({ staff_directory: people }) });
    renderSettings({ page: "staff" });

    const add = await screen.findByRole("button", { name: "Add person" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription("Up to 200 people.");
  });
});

describe("SettingsPage: how each department takes a transfer", () => {
  const helpFor = (name: string) =>
    `Cold puts the caller straight through. Warm: ${name} asks your colleague first. Use Cold for ring groups, queues or menus.`;
  const HELP = helpFor("the receptionist");
  /** The Departments row whose name field holds `name`. */
  const findRow = async (name: string) => {
    await screen.findByRole("region", { name: "Departments" });
    const input = await waitFor(() => {
      const found = screen
        .getAllByRole("textbox", { name: "Department name" })
        .find((el) => (el as HTMLInputElement).value === name);
      expect(found).toBeDefined();
      return found!;
    });
    return input.closest("li")!;
  };
  const group = (row: HTMLElement, name: "Rings" | "Transfer" | "Send notes") =>
    within(row).getByRole("radiogroup", { name: new RegExp(`^${name} for `) });
  const choices = (row: HTMLElement, name: "Rings" | "Transfer" | "Send notes") =>
    within(group(row, name))
      .getAllByRole("radio")
      .map((radio) => radio.closest("label")?.textContent);
  const chosen = (row: HTMLElement, name: "Rings" | "Transfer" | "Send notes") =>
    within(group(row, name))
      .getAllByRole("radio")
      .filter((radio) => (radio as HTMLInputElement).checked)
      .map((radio) => radio.closest("label")?.textContent);
  const notesEmail = (row: HTMLElement) => within(row).getByRole("textbox", { name: /^Notes email for / });

  it("each department row shows Transfer (Cold · Warm), Notes email and Send notes (Always · Ask the colleague · Never)", async () => {
    mockTenantApi({
      tenant: makeTenant({
        department_options: { support: { transfer: "warm", notes_email: "support@acme.test", send_notes: "always" } },
      }),
    });
    const { user } = renderSettings({ page: "departments" });

    // A department saved before transfers had options: Warm, no email, no notes. Nobody had to open Settings.
    const billing = await findRow("billing");
    expect(choices(billing, "Transfer")).toEqual(["Cold", "Warm"]);
    expect(chosen(billing, "Transfer")).toEqual(["Warm"]);
    expect(notesEmail(billing)).toHaveValue("");
    expect(choices(billing, "Send notes")).toEqual(["Always", "Ask the colleague", "Never"]);
    expect(chosen(billing, "Send notes")).toEqual(["Never"]);

    const support = await findRow("support");
    expect(chosen(support, "Transfer")).toEqual(["Warm"]);
    expect(notesEmail(support)).toHaveValue("support@acme.test");
    expect(chosen(support, "Send notes")).toEqual(["Always"]);

    // A new row starts the same way.
    await user.click(screen.getByRole("button", { name: "Add department" }));
    const added = screen.getAllByRole("textbox", { name: "Department name" })[2]!.closest("li")!;
    expect(chosen(added, "Transfer")).toEqual(["Warm"]);
    expect(notesEmail(added)).toHaveValue("");
    expect(chosen(added, "Send notes")).toEqual(["Never"]);
  });

  it("names each row's Transfer, Notes email and Send notes after its department", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    for (const name of ["billing", "support"]) {
      const row = await findRow(name);
      expect(within(row).getByRole("radiogroup", { name: `Transfer for ${name}` })).toBeInTheDocument();
      expect(within(row).getByRole("textbox", { name: `Notes email for ${name}` })).toBeInTheDocument();
      expect(within(row).getByRole("radiogroup", { name: `Send notes for ${name}` })).toBeInTheDocument();
    }
    // A new row, before it has a name, goes by its place, as its Remove button does.
    await user.click(screen.getByRole("button", { name: "Add department" }));
    expect(screen.getByRole("radiogroup", { name: "Transfer for department 3" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Notes email for department 3" })).toBeInTheDocument();
    // The visible labels are unchanged.
    expect(within(await findRow("billing")).getByText("Notes email")).toBeVisible();
  });

  it('keeps "Always" when the notes email is cleared and typed again', async () => {
    const { puts } = mockTenantApi({
      tenant: makeTenant({
        department_options: { billing: { transfer: "warm", notes_email: "billing@acme.test", send_notes: "always" } },
      }),
    });
    const { user } = renderSettings({ page: "departments" });

    const billing = await findRow("billing");
    expect(chosen(billing, "Send notes")).toEqual(["Always"]);
    await user.clear(notesEmail(billing));
    expect(chosen(billing, "Send notes")).toEqual(["Never"]); // no email, no notes
    await user.type(notesEmail(billing), "accounts@acme.test");
    expect(chosen(billing, "Send notes")).toEqual(["Always"]); // the choice comes back with the email

    // A choice of Never comes back as Never; only a row that was Never for want of an email starts asking.
    const support = await findRow("support");
    await user.type(notesEmail(support), "support@acme.test");
    expect(chosen(support, "Send notes")).toEqual(["Ask the colleague"]);
    await user.click(within(group(support, "Send notes")).getByRole("radio", { name: "Never" }));
    await user.clear(notesEmail(support));
    await user.type(notesEmail(support), "help@acme.test");
    expect(chosen(support, "Send notes")).toEqual(["Never"]);

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_options).toEqual({
      billing: { transfer: "warm", notes_email: "accounts@acme.test", send_notes: "always", ring: "department" },
      support: { transfer: "warm", notes_email: "help@acme.test", send_notes: "never", ring: "department" },
    });
  });

  it("a department can ring the fallback extension instead of its own phone", async () => {
    const { puts } = mockTenantApi({
      tenant: makeTenant({
        department_options: { support: { transfer: "warm", notes_email: null, send_notes: "never", ring: "fallback" } },
      }),
    });
    const { user } = renderSettings({ page: "departments" });

    const support = await findRow("support");
    expect(choices(support, "Rings")).toEqual(["Department", "Fallback"]);
    expect(chosen(support, "Rings")).toEqual(["Fallback"]);
    const billing = await findRow("billing");
    expect(chosen(billing, "Rings")).toEqual(["Department"]); // the start for a department saved without a choice

    await user.click(within(group(billing, "Rings")).getByRole("radio", { name: "Fallback" }));
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_options).toMatchObject({
      billing: { ring: "fallback" },
      support: { ring: "fallback" },
    });
  });

  it('"Ask the colleague" is not offered on a cold row', async () => {
    const { puts } = mockTenantApi({
      tenant: makeTenant({
        department_options: { support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always" } },
      }),
    });
    const { user } = renderSettings({ page: "departments" });

    const support = await findRow("support");
    expect(chosen(support, "Transfer")).toEqual(["Cold"]);
    expect(choices(support, "Send notes")).toEqual(["Always", "Never"]);

    // Asking the colleague, then going cold: nobody is asked, so no notes until someone chooses Always.
    const billing = await findRow("billing");
    await user.type(notesEmail(billing), "billing@acme.test");
    expect(chosen(billing, "Send notes")).toEqual(["Ask the colleague"]);
    await user.click(within(group(billing, "Transfer")).getByRole("radio", { name: "Cold" }));
    expect(choices(billing, "Send notes")).toEqual(["Always", "Never"]);
    expect(chosen(billing, "Send notes")).toEqual(["Never"]);

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_options).toEqual({
      billing: { transfer: "cold", notes_email: "billing@acme.test", send_notes: "never", ring: "department" },
      support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always", ring: "department" },
    });
  });

  it("Send notes is Never and disabled without an email, and becomes Ask the colleague when an email is typed on a warm row", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    const billing = await findRow("billing");
    expect(chosen(billing, "Send notes")).toEqual(["Never"]);
    for (const radio of within(group(billing, "Send notes")).getAllByRole("radio")) expect(radio).toBeDisabled();

    await user.type(notesEmail(billing), "billing@acme.test");
    expect(chosen(billing, "Send notes")).toEqual(["Ask the colleague"]);
    for (const radio of within(group(billing, "Send notes")).getAllByRole("radio")) expect(radio).toBeEnabled();

    // No email, no notes.
    await user.clear(notesEmail(billing));
    expect(chosen(billing, "Send notes")).toEqual(["Never"]);
    expect(within(group(billing, "Send notes")).getByRole("radio", { name: "Always" })).toBeDisabled();

    // On a cold row an email alone sends nothing: Always is a choice someone makes.
    const support = await findRow("support");
    await user.click(within(group(support, "Transfer")).getByRole("radio", { name: "Cold" }));
    await user.type(notesEmail(support), "support@acme.test");
    expect(chosen(support, "Send notes")).toEqual(["Never"]);
    await user.click(within(group(support, "Send notes")).getByRole("radio", { name: "Always" }));

    await user.type(notesEmail(billing), " billing@acme.test ");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_options).toEqual({
      billing: { transfer: "warm", notes_email: "billing@acme.test", send_notes: "ask", ring: "department" },
      support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always", ring: "department" },
    });
  });

  it("refuses a notes email that isn't an address", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    const billing = await findRow("billing");
    await user.type(notesEmail(billing), "billing at acme");
    await user.click(saveButton());

    expect(await within(billing).findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(notesEmail(billing)).toHaveAttribute("aria-invalid", "true");
    expect(notesEmail(billing)).toHaveAccessibleDescription("Enter a valid email address.");
    expect(notesEmail(billing)).toHaveFocus();
    expect(puts).toHaveLength(0);
  });

  it("renaming a row keeps its options; removing it drops them", async () => {
    const { puts } = mockTenantApi({
      tenant: makeTenant({
        department_options: {
          billing: { transfer: "cold", notes_email: "billing@acme.test", send_notes: "always" },
          support: { transfer: "warm", notes_email: "support@acme.test", send_notes: "ask" },
        },
      }),
    });
    const { user } = renderSettings({ page: "departments" });

    const billing = await findRow("billing");
    const name = within(billing).getByRole("textbox", { name: "Department name" });
    await user.clear(name);
    await user.type(name, "Accounts");
    await user.tab();
    expect(chosen(billing, "Transfer")).toEqual(["Cold"]);
    expect(notesEmail(billing)).toHaveValue("billing@acme.test");
    expect(chosen(billing, "Send notes")).toEqual(["Always"]);

    await user.click(screen.getByRole("button", { name: "Remove support" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove support?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(1);

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ accounts: "1001" });
    expect(puts[0]?.department_options).toEqual({
      accounts: { transfer: "cold", notes_email: "billing@acme.test", send_notes: "always", ring: "department" },
    });
  });

  it("sends no options for departments left as they were", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "departments" });

    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "1");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_options).toEqual({});
  });

  const problems: Array<{
    message: string;
    options: Record<string, DepartmentOptions>;
    row: string;
    field: (row: HTMLElement) => HTMLElement;
  }> = [
    {
      message: "Choose a notes email before sending notes.",
      options: { billing: { transfer: "warm", notes_email: null, send_notes: "always" } },
      row: "billing",
      field: (row: HTMLElement) => notesEmail(row),
    },
    {
      message: "A cold transfer can't ask the colleague.",
      options: { support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "ask" } },
      row: "support",
      field: (row: HTMLElement) => group(row, "Send notes"),
    },
    {
      message: "There's no department called billing.",
      options: {},
      row: "billing",
      field: (row: HTMLElement) => within(row).getByRole("textbox", { name: "Department name" }),
    },
  ];
  it.each(problems)("the 422 message $message appears under the right field", async ({ message, options, row, field }) => {
    mockTenantApi({
      tenant: makeTenant({ department_options: options }),
      put: () => HttpResponse.json({ detail: message }, { status: 422 }),
    });
    const { user } = renderSettings({ page: "departments" });

    const target = await findRow(row);
    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "1");
    await user.click(saveButton());

    await waitFor(() => expect(field(target)).toHaveAccessibleDescription(message));
    expect(field(target)).toHaveAttribute("aria-invalid", "true");
    expect(within(target).getByRole("alert")).toHaveTextContent(message);
    expect(field(target).contains(document.activeElement)).toBe(true);
    expect(screen.queryByText("Your changes weren't saved")).not.toBeInTheDocument();
  });

  it("puts a 422 for a department's notes email on that row", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ["body", "department_options", "support", "notes_email"], msg: "value is not a valid email address", type: "x" },
            ],
          },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ page: "departments" });

    const support = await findRow("support");
    await user.type(notesEmail(support), "s@acme.test");
    await user.click(saveButton());

    await waitFor(() => expect(notesEmail(support)).toHaveAccessibleDescription("value is not a valid email address"));
    expect(notesEmail(support)).toHaveFocus();
  });

  it("explains Cold and Warm in the help line", async () => {
    mockTenantApi();
    renderSettings({ page: "departments" });

    const section = await screen.findByRole("region", { name: "Departments" });
    expect(within(section).getByText(HELP)).toBeInTheDocument();
    const billing = await findRow("billing");
    expect(group(billing, "Transfer")).toHaveAccessibleDescription(HELP);
  });

  it("names the organisation's receptionist in the help line, as saved, or says the receptionist", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ receptionist_name: "Noor" }) });
    const { user } = renderSettings({ page: "departments" });
    expect(within(await screen.findByRole("region", { name: "Departments" })).getByText(helpFor("Noor"))).toBeInTheDocument();

    // The name is set on Voice and greeting; once saved, Departments uses it.
    await openPage(user, "Voice and greeting");
    const name = await screen.findByLabelText("Receptionist name");
    await user.clear(name);
    await user.type(name, "Layla");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    await openPage(user, "Departments");
    expect(within(await screen.findByRole("region", { name: "Departments" })).getByText(helpFor("Layla"))).toBeInTheDocument();

    await openPage(user, "Voice and greeting");
    await user.clear(await screen.findByLabelText("Receptionist name"));
    await user.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(2));
    await openPage(user, "Departments");
    expect(
      within(await screen.findByRole("region", { name: "Departments" })).getByText(helpFor("the receptionist")),
    ).toBeInTheDocument();
  });

  it("says the receptionist in the help line when the organisation has no name for it", async () => {
    mockTenantApi({ tenant: makeTenant({ receptionist_name: null }) });
    renderSettings({ page: "departments" });
    const section = await screen.findByRole("region", { name: "Departments" });
    expect(within(section).getByText(helpFor("the receptionist"))).toBeInTheDocument();
  });
});

describe("SettingsPage: persona prompt", () => {
  it("counts characters and flags the limit in words", async () => {
    mockTenantApi({ tenant: makeTenant({ ai_persona_prompt: "Hello" }) });
    const { user } = renderSettings();

    const prompt = await screen.findByLabelText("Persona & instructions");
    expect(prompt).toHaveAccessibleDescription(/5 \/ 20,000 characters/);

    await user.click(prompt);
    await user.paste("x".repeat(20_000));
    expect(prompt).toHaveAccessibleDescription(/20,005 \/ 20,000 characters \(5 over the limit\)/);

    await user.tab();
    expect(await screen.findByText("Shorten the instructions to 20,000 characters or fewer.")).toBeInTheDocument();
  });
});

describe("SettingsPage: voice selection", () => {
  const voiceSelect = () => screen.findByRole("combobox", { name: "Receptionist voice" });

  it("shows the current voice, its gender, style and description without opening the picker", async () => {
    mockTenantApi({ tenant: makeTenant({ ai_voice: "Kore" }) });
    renderSettings();

    const select = await voiceSelect();
    expect(select).toHaveValue("Kore");
    expect(select).toHaveAccessibleDescription(
      "Kore · Female · Firm — Clear and assured; sounds composed and in control.",
    );
    expect(screen.queryByRole("radio", { name: /Kore/ })).not.toBeInTheDocument();
  });

  it("offers thirteen voices grouped by gender, each with gender and style, and marks the default", async () => {
    mockTenantApi({ tenant: makeTenant({ ai_voice: "Kore" }) });
    renderSettings();

    const select = await voiceSelect();
    const options = within(select).getAllByRole("option");
    expect(options).toHaveLength(13);
    expect(within(select).getByRole("option", { name: "Kore — Female · Firm" })).toBeInTheDocument();
    expect(within(select).getByRole("option", { name: "Aoede — Female · Breezy (Default)" })).toBeInTheDocument();
    expect(options.filter((o) => o.textContent?.includes("(Default)"))).toHaveLength(1);
    expect(within(select).getAllByRole("group").map((g) => g.getAttribute("label"))).toEqual(["Female", "Male", "Not stated"]);
  });

  it("doesn't save a newly picked voice until Save is pressed", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    const { user } = renderSettings();

    const select = await voiceSelect();
    await user.selectOptions(select, "Charon");
    expect(select).toHaveAccessibleDescription(/^Charon · Male · Informative — .* Callers hear Aoede until you save\.$/);
    expect(puts).toHaveLength(0);

    await user.click(saveButton());
    expect(await screen.findByText(SAVED)).toBeInTheDocument();
    expect(puts).toHaveLength(1);
    expect(puts[0]?.ai_voice).toBe("Charon");
    expect(select).not.toHaveAccessibleDescription(/until you save/);
  });

  it("previews the voice picked in the select, before saving, and stops it", async () => {
    const play = vi.spyOn(HTMLMediaElement.prototype, "play");
    const { puts } = mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    const { user } = renderSettings();

    const select = await voiceSelect();
    await user.selectOptions(select, "Sulafat");
    await user.click(screen.getByRole("button", { name: "Preview Sulafat" }));

    expect(play).toHaveBeenCalledTimes(1);
    expect((play.mock.contexts[0] as HTMLAudioElement).src).toMatch(/\/api\/voices\/Sulafat\/preview/);
    expect(screen.getByText("Playing the Sulafat sample.")).toBeInTheDocument();
    expect(puts).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Stop Sulafat sample" }));
    expect(await screen.findByRole("button", { name: "Preview Sulafat" })).toBeInTheDocument();
    expect(screen.queryByText("Playing the Sulafat sample.")).not.toBeInTheDocument();
    play.mockRestore();
  });
});


// A tiny WAV header ("RIFF....WAVE"): what the preview route answers with.
const WAV = new Uint8Array([82, 73, 70, 70, 36, 0, 0, 0, 87, 65, 86, 69]);

/**
 * Web Audio as Listen uses it: the page's Content-Security-Policy (media-src falls back to 'self') refuses blob:
 * and data: audio, so the recording is decoded and played through an AudioContext, not an <audio> element.
 */
class FakeAudioContext {
  static last: FakeAudioContext | null = null;
  state = "running";
  destination = {};
  decoded: number[][] = [];
  playing = false;
  constructor() {
    FakeAudioContext.last = this;
  }
  decodeAudioData(data: ArrayBuffer) {
    this.decoded.push([...new Uint8Array(data)]);
    return Promise.resolve({ duration: 6 });
  }
  createBufferSource() {
    return {
      buffer: null as unknown,
      onended: null as null | (() => void),
      connect: () => {},
      start: () => {
        this.playing = true;
      },
      stop: () => {
        this.playing = false;
      },
    };
  }
  resume() {
    return Promise.resolve();
  }
  close() {
    this.state = "closed";
    this.playing = false;
    return Promise.resolve();
  }
}

const wav = () => new HttpResponse(WAV, { headers: { "Content-Type": "audio/wav" } });

describe("SettingsPage: AI notice", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    FakeAudioContext.last = null;
  });

  it("notice field shows the default when empty and saves a custom wording", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    expect(notice).toHaveValue("");
    expect(notice).toHaveAttribute("placeholder", DEFAULT_TEMPLATE);
    expect(await screen.findByText(`“${DEFAULT_HEARD}”`)).toBeInTheDocument();
    expect(screen.getByText("Standard wording")).toBeInTheDocument();
    expect(screen.getByText("Recorded")).toBeInTheDocument();

    const wording = "You're speaking with {organisation}'s AI assistant. Calls are recorded.";
    await user.click(notice);
    await user.paste(wording);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ ai_notice_template: wording });
  });

  it("notice validation message appears under the field", async () => {
    const message = "The notice must say the caller is speaking with an AI.";
    const { puts } = mockTenantApi({ put: () => HttpResponse.json({ detail: message }, { status: 422 }) });
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    await user.click(notice);
    await user.paste("Hello, this call is recorded.");
    await user.click(saveButton());

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(puts[0]).toMatchObject({ ai_notice_template: "Hello, this call is recorded." });
    expect(notice).toHaveAttribute("aria-invalid", "true");
    expect(notice).toHaveAccessibleDescription(/must say the caller is speaking with an AI\./);
    expect(notice).toHaveFocus();
    // On the field, not in the banner at the top.
    expect(screen.queryByText("Your changes weren't saved")).not.toBeInTheDocument();
  });

  it("shows the server's refusal to record by the Record calls checkbox, and puts it back to off", async () => {
    const message = "Add that the call is recorded to the AI notice first.";
    const { puts } = mockTenantApi({ put: () => HttpResponse.json({ detail: message }, { status: 422 }) });
    const { user } = renderSettings({ page: "receptionist" });

    const record = await screen.findByRole("checkbox", { name: "Record calls" });
    await user.click(record);
    expect(record).toBeChecked();
    await user.click(saveButton());

    expect(await screen.findByText(message)).toBeVisible();
    expect(puts[0]).toMatchObject({ call_recording_enabled: true });
    expect(screen.getByRole("checkbox", { name: "Record calls" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Record calls" })).toHaveAccessibleDescription(message);
    // The checkbox was set from code, so the page sends focus to it, by the message.
    expect(screen.getByRole("checkbox", { name: "Record calls" })).toHaveFocus();
    expect(screen.queryByText("Your changes weren't saved")).not.toBeInTheDocument();
  });

  it("says on the notice page, with a link, that recording must be turned off first", async () => {
    const message =
      "Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: callers must be told while recording is on.";
    mockTenantApi({ tenant: makeTenant({ call_recording_enabled: true }), put: () => HttpResponse.json({ detail: message }, { status: 422 }) });
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    await user.click(notice);
    await user.paste("Hello, you're through to the AI assistant. This call is transcribed.");
    await user.click(saveButton());

    expect(await screen.findByText(message)).toBeVisible();
    // One alert, with the message and the way to the page.
    const alerts = screen.getAllByRole("alert");
    expect(alerts).toHaveLength(1);
    expect(alerts[0]).toHaveTextContent("Your changes weren't saved");
    expect(alerts[0]).toHaveTextContent(message);
    expect(within(alerts[0]!).getByRole("link", { name: "Voice and greeting" })).toHaveAttribute("href", "/settings/receptionist");
  });

  it("gives the message alone, no link, when the person can't open the page with the recording card", async () => {
    const message =
      "Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: callers must be told while recording is on.";
    mockTenantApi({ tenant: makeTenant({ call_recording_enabled: true }), put: () => HttpResponse.json({ detail: message }, { status: 422 }) });
    const me = withCaps(makeMe("admin"), { remove: ["settings.reception", "recordings.manage"] });
    const { user } = renderSettings({ me, page: "ai-notice" });
    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    await user.click(notice);
    await user.paste("Hello, you're through to the AI assistant. This call is transcribed.");
    await user.click(saveButton());
    expect(await screen.findByText(message)).toBeVisible();
    const alerts = screen.getAllByRole("alert");
    expect(alerts).toHaveLength(1);
    expect(within(alerts[0]!).queryByRole("link")).not.toBeInTheDocument();
  });

  it("still sends any other refusal to the usual place", async () => {
    mockTenantApi({ put: () => HttpResponse.json({ detail: "Something else went wrong." }, { status: 422 }) });
    const { user } = renderSettings({ page: "receptionist" });
    await user.click(await screen.findByRole("checkbox", { name: "Record calls" }));
    await user.click(saveButton());
    expect(await screen.findByText("Something else went wrong.")).toBeVisible();
    expect(screen.getByText("Your changes weren't saved")).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "Record calls" })).toBeChecked();
  });

  it("Listen plays the preview", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const bodies: unknown[] = [];
    mockTenantApi({
      preview: (body) => {
        bodies.push(body);
        return wav();
      },
    });
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    const listen = screen.getByRole("button", { name: "Listen" });
    await user.click(listen);
    await waitFor(() => expect(listen).toHaveAccessibleName("Stop"));
    expect(bodies).toEqual([{ template: null }]); // an empty field is the standard wording
    const audio = FakeAudioContext.last!;
    expect(audio.decoded).toEqual([[...WAV]]);
    expect(audio.playing).toBe(true);
    expect(listen).toHaveFocus();

    await user.click(listen);
    expect(audio.state).toBe("closed");
    expect(listen).toHaveAccessibleName("Listen");

    // A draft is spoken as typed, without saving it.
    const draft = "You're through to {organisation}'s AI assistant. Calls are recorded.";
    await user.click(notice);
    await user.paste(draft);
    await user.click(listen);
    await waitFor(() => expect(listen).toHaveAccessibleName("Stop"));
    expect(bodies[1]).toEqual({ template: draft });
    expect(FakeAudioContext.last!.playing).toBe(true);
  });

  it("Listen shows a wording it can't play under the field, and a rate limit beside the button", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const message = "Only {receptionist_name} and {organisation} can be filled in.";
    let answer = () => HttpResponse.json({ detail: message }, { status: 422 });
    mockTenantApi({ preview: () => answer() });
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    await user.click(notice);
    await user.paste("Hi from {company}, an AI line. Calls are recorded.");
    await user.click(screen.getByRole("button", { name: "Listen" }));

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(notice).toHaveAttribute("aria-invalid", "true");
    expect(FakeAudioContext.last!.playing).toBe(false);

    answer = () => HttpResponse.json({ detail: "Rate limit exceeded" }, { status: 429 });
    await user.click(screen.getByRole("button", { name: "Listen" }));
    expect(await screen.findByText("Too many previews. Wait a minute and try again.")).toBeInTheDocument();
  });

  it("Reset to default clears the template", async () => {
    const custom = "You're through to Acme's AI assistant. Calls are recorded.";
    const { puts } = mockTenantApi({
      tenant: makeTenant({ ai_notice_template: custom }),
      notice: { enabled: true, text: custom, is_default: false, audio_ready: true, problem: null },
    });
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    expect(notice).toHaveValue(custom);
    expect(await screen.findByText("Your wording")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reset to default" }));

    expect(notice).toHaveValue("");
    expect(notice).toHaveFocus(); // the button goes away with the wording
    expect(screen.queryByRole("button", { name: "Reset to default" })).not.toBeInTheDocument();
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ ai_notice_template: null });
  });

  it("a checkbox turns the notice off, on by default, with a warning while it's off", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    const toggle = await screen.findByRole("checkbox", { name: "Play this notice on calls" });
    expect(toggle).toBeChecked();
    expect(notice).toBeEnabled();
    expect(screen.queryByText(/Calls will open straight into the receptionist/)).not.toBeInTheDocument();

    await user.click(toggle);
    expect(toggle).not.toBeChecked();
    expect(notice).toBeDisabled();
    expect(screen.getByText(/Calls will open straight into the receptionist/)).toBeInTheDocument();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ ai_notice_enabled: false });
  });

  it("counts the notice as it's spoken, with a receptionist name at its longest", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "ai-notice" });

    const notice = await screen.findByRole("textbox", { name: "AI notice" });
    await user.click(notice);
    // 40 for any name + ", " + "Acme Corp" + "'s AI. Recorded." = 40 + 2 + 9 + 16
    await user.paste("{receptionist_name}, {organisation}'s AI. Recorded.");
    expect(notice).toHaveAccessibleDescription(/67 \/ 240 characters/);

    await user.paste(" More words".repeat(20)); // 67 + 220 = 287
    expect(notice).toHaveAccessibleDescription(/287 \/ 240 characters \(47 over the limit\)/);
  });

  it("asks for a receptionist name when the wording uses one and none is set", async () => {
    const wording = "{receptionist_name} here, {organisation}'s AI assistant. Calls are recorded.";
    mockTenantApi({
      tenant: makeTenant({ ai_notice_template: wording, receptionist_name: null }),
      notice: { enabled: true, text: DEFAULT_HEARD, is_default: false, audio_ready: true, problem: null },
    });
    const { user } = renderSettings({ page: "ai-notice" });

    expect(await screen.findByText(/Set a receptionist name in/)).toBeInTheDocument();
    const hint = screen.getByText(/Set a receptionist name in/).closest("p")!;
    expect(within(hint).getByRole("link", { name: "Voice and greeting" })).toHaveAttribute("href", "/settings/receptionist#ai-receptionist-name");
    // The name is on Voice and greeting.
    await openPage(user, "Voice and greeting");
    await user.type(await screen.findByLabelText("Receptionist name"), "Sarah");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    await openPage(user, "AI notice");
    await screen.findByRole("textbox", { name: "AI notice" });
    expect(screen.queryByText(/Set a receptionist name in/)).not.toBeInTheDocument();
  });

  it("says why a saved wording isn't used, and when the recording isn't ready", async () => {
    mockTenantApi({
      tenant: makeTenant({ ai_notice_template: "Acme's AI line. Calls are recorded." }),
      notice: { enabled: true, text: DEFAULT_HEARD, is_default: false, audio_ready: false,
               problem: "The notice can be up to 240 characters." },
    });
    renderSettings({ page: "ai-notice" });

    expect(await screen.findByText(/^Your wording isn't in use/)).toHaveTextContent(
      "Your wording isn't in use: The notice can be up to 240 characters. Callers hear the standard wording until you change it.",
    );
    expect(screen.getByText(/^Not recorded yet/)).toBeInTheDocument();
  });
});

describe("SettingsPage: transcript in summary emails", () => {
  it("transcript checkbox off by default and saves", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "email-summaries" });

    const section = await screen.findByRole("region", { name: "Email summaries" });
    // The page shares its email page with Report attachments, so the card's words are in its "?".
    expect(within(section).getByRole("button", { name: "More about Email summaries" })).toBeInTheDocument();
    const include = within(section).getByRole("checkbox", { name: "Include the transcript in summary emails" });
    expect(include).not.toBeChecked();
    await user.click(include);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ email_include_transcript: true });
  });
});

describe("SettingsPage: meetings", () => {
  it("is on the Voice and greeting page, and saves the switch and the limit", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "receptionist" });

    const section = await screen.findByRole("region", { name: "Meetings" });
    await user.click(within(section).getByRole("checkbox", { name: "Meetings" }));
    await user.selectOptions(within(section).getByRole("combobox", { name: "People per meeting" }), "8");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ meetings_enabled: true, meetings_max_people: 8 });
  });

  it("is left off the page for someone without settings.reception", async () => {
    mockTenantApi();
    renderSettings({ me: withCaps(makeMe("manager"), { remove: ["settings.reception"] }), page: "receptionist" });
    await screen.findByText("You don't have permission to view this page");
    expect(screen.queryByRole("region", { name: "Meetings" })).not.toBeInTheDocument();
  });
});

describe("SettingsPage: phone system wiring", () => {
  it("wiring fields shown to super admin only", async () => {
    mockTenantApi();
    const { unmount } = renderSettings({ page: "phone-system" });
    await screen.findByLabelText("PBX host / IP");
    expect(screen.queryByLabelText("Trunk name")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Route name")).not.toBeInTheDocument();
    unmount();

    mockTenantApi();
    renderSettings({ me: makeMe("super_admin"), page: "phone-system" });
    expect(await screen.findByLabelText("Trunk name")).toHaveValue("acme-pbx");
    expect(screen.getByLabelText("Route name")).toHaveValue("from-acme");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
    // Already wired: nothing to suggest.
    expect(screen.queryByRole("button", { name: "Use suggested names" })).not.toBeInTheDocument();
  });

  const unwired = () => makeTenant({ asterisk_trunk: null, asterisk_context: null });

  it("saving another setting on an unwired organisation sends no wiring", async () => {
    const { puts } = mockTenantApi({ tenant: unwired() });
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    // Empty, with the subdomain's names only as suggestions: a guessed name would start line monitoring.
    const trunk = await screen.findByLabelText("Trunk name");
    const route = screen.getByLabelText("Route name");
    expect(trunk).toHaveValue("");
    expect(route).toHaveValue("");
    expect(trunk).toHaveAttribute("placeholder", "acme-pbx");
    expect(route).toHaveAttribute("placeholder", "from-acme");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("AMI username"), "2");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts).toHaveLength(1);
    expect(puts[0]).toMatchObject({ ami_username: "aiuser2" });
    expect(puts[0]).not.toHaveProperty("asterisk_trunk");
    expect(puts[0]).not.toHaveProperty("asterisk_context");
  });

  it("the suggestion button fills both fields, as unsaved changes", async () => {
    const { puts } = mockTenantApi({ tenant: unwired() });
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const trunk = await screen.findByLabelText("Trunk name");
    const route = screen.getByLabelText("Route name");
    const suggest = screen.getByRole("button", { name: "Use suggested names" });
    expect(suggest).toHaveAccessibleDescription("From the subdomain: acme-pbx and from-acme.");
    await user.click(suggest);

    expect(trunk).toHaveValue("acme-pbx");
    expect(route).toHaveValue("from-acme");
    // The button has gone with its job done: focus lands on what it filled in.
    expect(trunk).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Use suggested names" })).not.toBeInTheDocument();
    expect(trunk).toHaveAccessibleDescription(/Suggested from the subdomain\. Not saved yet\./);
    expect(route).toHaveAccessibleDescription(/Suggested from the subdomain\. Not saved yet\./);
    // Nothing is saved until Save.
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();
    expect(puts).toHaveLength(0);

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ asterisk_trunk: "acme-pbx", asterisk_context: "from-acme" });
  });

  it("Discard clears the suggested names", async () => {
    const { puts } = mockTenantApi({ tenant: unwired() });
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const trunk = await screen.findByLabelText("Trunk name");
    const route = screen.getByLabelText("Route name");
    await user.click(screen.getByRole("button", { name: "Use suggested names" }));
    expect(trunk).toHaveValue("acme-pbx");
    await user.click(screen.getByRole("button", { name: "Discard" }));

    expect(trunk).toHaveValue("");
    expect(route).toHaveValue("");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use suggested names" })).toBeInTheDocument();
    expect(puts).toHaveLength(0);
  });

  it.each([
    ["Trunk name", "Another organisation already uses this trunk.", "globex-pbx"],
    ["Route name", "Another organisation already uses this route.", "from-globex"],
  ])("409 wiring clash shown under the field (%s)", async (label, message, value) => {
    mockTenantApi({ put: () => HttpResponse.json({ detail: message }, { status: 409 }) });
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const field = await screen.findByLabelText(label);
    await user.clear(field);
    await user.type(field, value);
    await user.click(saveButton());

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription(new RegExp(message.replace(/\./g, "\\.")));
    expect(field).toHaveFocus();
    expect(screen.getByLabelText("Subdomain")).toHaveAttribute("aria-invalid", "false");
    expect(screen.queryByText("That subdomain is already in use.")).not.toBeInTheDocument();
  });

  it("refuses a wiring name Asterisk couldn't use", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const trunk = await screen.findByLabelText("Trunk name");
    await user.clear(trunk);
    await user.type(trunk, "acme pbx");
    await user.click(saveButton());

    expect(await screen.findByText("Use letters, digits, full stops, hyphens and underscores only (up to 64).")).toBeInTheDocument();
    expect(trunk).toHaveFocus();
    expect(puts).toHaveLength(0);
  });
});

describe("SettingsPage: staff dialling out", () => {
  const dialOut = () => screen.findByRole("checkbox", { name: "Staff can dial outside numbers through Keevah" });

  it("is off to start with, and shows the prefix only once it's on", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ page: "dial-out" });

    const box = await dialOut();
    expect(box).not.toBeChecked();
    expect(screen.queryByLabelText(/Outside line prefix/)).not.toBeInTheDocument();

    await user.click(box);
    const prefix = screen.getByLabelText(/Outside line prefix/);
    expect(prefix).toHaveAttribute("inputmode", "numeric");
    await user.type(prefix, "9");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ dial_out_enabled: true, outside_line_prefix: "9" });
  });

  it("refuses a prefix that isn't up to 4 digits, under the field", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ dial_out_enabled: true }) });
    const { user } = renderSettings({ page: "dial-out" });

    await dialOut();
    const prefix = screen.getByLabelText(/Outside line prefix/);
    await user.type(prefix, "99a");
    await user.click(saveButton());

    await waitFor(() => expect(prefix).toHaveAccessibleDescription(/Use up to 4 digits, or leave it empty\./));
    expect(prefix).toHaveAttribute("aria-invalid", "true");
    expect(puts).toHaveLength(0);
  });

  it("keeps the saved prefix when dial-out is turned off", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ dial_out_enabled: true, outside_line_prefix: "9" }) });
    const { user } = renderSettings({ page: "dial-out" });

    expect(await screen.findByLabelText(/Outside line prefix/)).toHaveValue("9");
    await user.click(await dialOut());
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]?.dial_out_enabled).toBe(false);
    expect(puts[0]).not.toHaveProperty("outside_line_prefix");
  });

  it("puts the server's word on the prefix under the field", async () => {
    mockTenantApi({
      tenant: makeTenant({ dial_out_enabled: true }),
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "outside_line_prefix"], msg: "Use up to 4 digits, or leave it empty.", type: "value_error" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ page: "dial-out" });

    await dialOut();
    const prefix = screen.getByLabelText(/Outside line prefix/);
    await user.type(prefix, "0");
    await user.click(saveButton());
    await waitFor(() => expect(prefix).toHaveAccessibleDescription(/Use up to 4 digits, or leave it empty\./));
  });
});

describe("SettingsPage: dial-out PINs", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: null };
  const SAM = { name: "Sam Lee", extension: "1024", department: null };

  /** The staff-pins API; what was sent is recorded (the test reads it, the app never logs it). */
  function mockPins({ put }: { put?: () => Response } = {}) {
    const sent = { set: [] as Array<{ name: string; pin: string }>, removed: [] as string[] };
    server.use(
      http.put("/api/tenants/:id/staff-pins", async ({ request }) => {
        sent.set.push((await request.json()) as { name: string; pin: string });
        return put ? put() : new HttpResponse(null, { status: 204 });
      }),
      http.delete("/api/tenants/:id/staff-pins/:name", ({ params }) => {
        sent.removed.push(String(params.name));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    return sent;
  }

  const rowOf = async (name: string) => {
    const staff = await screen.findByRole("region", { name: "Staff directory" });
    const input = await waitFor(() => {
      const found = within(staff)
        .getAllByRole("textbox", { name: "Name" })
        .find((el) => (el as HTMLInputElement).value === name);
      expect(found).toBeDefined();
      return found!;
    });
    return input.closest("li")!;
  };

  it("says who has a PIN, and that renaming someone removes it", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM], staff_with_pin: ["John Smith"] }) });
    renderSettings({ page: "staff" });

    const john = await rowOf("John Smith");
    expect(within(john).getByText("PIN set")).toBeInTheDocument();
    expect(within(john).getByRole("button", { name: "Change or remove the dial-out PIN for John Smith" })).toHaveAccessibleDescription(
      "PIN set",
    );
    const sam = await rowOf("Sam Lee");
    expect(within(sam).getByText("No PIN")).toBeInTheDocument();
    expect(within(sam).getByRole("button", { name: "Set the dial-out PIN for Sam Lee" })).toBeInTheDocument();
    expect(screen.getByText(/Renaming someone removes their PIN\./)).toBeInTheDocument();
  });

  it("asks a new or renamed person to be saved first", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });

    const john = await rowOf("John Smith");
    const name = within(john).getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "John Smyth");
    expect(within(john).getByText("Save first")).toBeInTheDocument();
    expect(within(john).queryByRole("button", { name: /dial-out PIN/ })).not.toBeInTheDocument();
  });

  it("sets a PIN in a masked number field, then shows it's set", async () => {
    const sent = mockPins();
    let tenant = makeTenant({ staff_directory: [JOHN] });
    const { puts, gets } = mockTenantApi({ get: () => HttpResponse.json(tenant) });
    const { user } = renderSettings({ page: "staff" });

    const john = await rowOf("John Smith");
    await user.click(within(john).getByRole("button", { name: "Set the dial-out PIN for John Smith" }));
    const dialog = await screen.findByRole("dialog", { name: "Dial-out PIN for John Smith" });
    expect(within(dialog).getByText(/Renaming someone removes their PIN\./)).toBeInTheDocument();
    const pin = within(dialog).getByLabelText("PIN");
    expect(pin).toHaveAttribute("type", "password");
    expect(pin).toHaveAttribute("inputmode", "numeric");
    expect(pin).toHaveAttribute("autocomplete", "off");

    await user.type(pin, "12");
    await user.click(within(dialog).getByRole("button", { name: "Save PIN" }));
    expect(await within(dialog).findByText("Use 4 to 6 digits.")).toBeInTheDocument();
    expect(sent.set).toEqual([]);

    tenant = { ...tenant, staff_with_pin: ["John Smith"] };
    const before = gets.length;
    await user.clear(pin);
    await user.type(pin, "4821");
    await user.click(within(dialog).getByRole("button", { name: "Save PIN" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.set).toEqual([{ name: "John Smith", pin: "4821" }]);
    expect(await screen.findByText("PIN set for John Smith.")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("4821");
    // The organisation is asked again, so the row says so; the settings form itself isn't saved.
    await waitFor(() => expect(within(john).getByText("PIN set")).toBeInTheDocument());
    expect(gets.length).toBeGreaterThan(before);
    expect(puts).toHaveLength(0);
  });

  it("shows the server's reason for a PIN that's too easy under the field", async () => {
    mockPins({ put: () => HttpResponse.json({ detail: [{ loc: ["body", "pin"], msg: "Choose a PIN that's harder to guess.", type: "value_error" }] }, { status: 422 }) });
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });

    const john = await rowOf("John Smith");
    await user.click(within(john).getByRole("button", { name: "Set the dial-out PIN for John Smith" }));
    const dialog = await screen.findByRole("dialog", { name: "Dial-out PIN for John Smith" });
    const pin = within(dialog).getByLabelText("PIN");
    await user.type(pin, "1234");
    await user.click(within(dialog).getByRole("button", { name: "Save PIN" }));

    await waitFor(() => expect(pin).toHaveAccessibleDescription(/Choose a PIN that's harder to guess\./));
    expect(pin).toHaveAttribute("aria-invalid", "true");
  });

  it("removes a PIN", async () => {
    const sent = mockPins();
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN], staff_with_pin: ["John Smith"] }) });
    const { user } = renderSettings({ page: "staff" });

    const john = await rowOf("John Smith");
    await user.click(within(john).getByRole("button", { name: "Change or remove the dial-out PIN for John Smith" }));
    const dialog = await screen.findByRole("dialog", { name: "Dial-out PIN for John Smith" });
    expect(within(dialog).getByLabelText("New PIN")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Remove PIN" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.removed).toEqual(["John Smith"]);
    expect(await screen.findByText(/PIN removed for John Smith\./)).toBeInTheDocument();
  });
});

describe("SettingsPage: what each person can change", () => {
  it("shows a Manager the Departments and Opening hours pages only", async () => {
    mockTenantApi();
    const { user } = renderSettings({ me: makeMe("manager"), page: "departments" });
    expect(await screen.findByRole("heading", { level: 1, name: "Departments" })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Settings" });
    const pages = within(nav)
      .getAllByRole("link", { hidden: true })
      .map((l) => l.textContent);
    expect(pages).toEqual(["Knowledge", "Opening hours", "Departments", "Staff directory", "Blocked numbers", "My account"]);
    expect(screen.queryByRole("heading", { name: "PBX connection" })).toBeNull();

    await openPage(user, "Opening hours");
    expect(screen.getByLabelText("Time zone")).toBeDisabled();
  });

  it("sends a Manager's save with only what they may change", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("manager"), page: "departments" });
    const fallback = await screen.findByRole("textbox", { name: "Fallback extension" });
    await user.clear(fallback);
    await user.type(fallback, "200");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(Object.keys(puts[0]!).sort()).toEqual([
      "ai_fallback_extension",
      "allow_live_transfer",
      "department_extensions",
      "department_options",
      "opening_hours",
      "press_zero_enabled",
      "staff_directory",
      "staff_extension_length",
      "staff_match_caller_name",
      "staff_strip_prefixes",
    ]);
  });

  it("refuses a page with nothing the person can change", async () => {
    mockTenantApi();
    renderSettings({ me: makeMe("manager"), page: "phone-system" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });

  it("starts a Manager at /settings on the first page they can use", async () => {
    mockTenantApi();
    const withKnowledge: RouteObject[] = [
      { path: "/settings", element: <SettingsLayout />, children: [{ index: true, element: <SettingsHome /> }, { path: "knowledge", element: <p>Knowledge page</p> }] },
    ];
    const { router } = renderRoutes(withKnowledge, { me: makeMe("manager"), path: "/settings" });
    expect(await screen.findByText("Knowledge page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/knowledge");
  });
});

describe("SettingsPage: shorter layout", () => {
  it("voice and greeting: name and voice share a row", async () => {
    mockTenantApi();
    renderSettings({ page: "receptionist" });
    const name = await screen.findByLabelText("Receptionist name");
    const row = name.closest("[data-slot=field-row]");
    expect(row).not.toBeNull();
    expect(row).toContainElement(screen.getByLabelText(/Receptionist voice/));
  });

  it("voice and greeting: the persona box starts small and grows with its text", async () => {
    mockTenantApi();
    renderSettings({ page: "receptionist" });
    const persona = await screen.findByLabelText(/Persona/);
    expect(persona).toHaveAttribute("rows", "5");
  });
});

describe("SettingsPage: departments on one line", () => {
  it("departments show column headers once and keep a label on every input", async () => {
    mockTenantApi();
    renderSettings({ page: "departments" });
    const emails = await screen.findAllByRole("textbox", { name: /^Notes email for / });
    expect(emails).toHaveLength(2);
    expect(screen.getAllByText("Notes email", { selector: "[data-column-head]" })).toHaveLength(1);
    expect(screen.getAllByText("Send notes", { selector: "[data-column-head]" })).toHaveLength(1);
  });

  it("Tab reaches a department's settings before its delete button", async () => {
    mockTenantApi();
    renderSettings({ page: "departments" });
    const [remove] = await screen.findAllByRole("button", { name: /^Remove / });
    const row = remove!.closest("li")!;
    const radios = within(row).getAllByRole("radio");
    const last = radios[radios.length - 1]!;
    // The remove button follows every other control in the row, as it sits at the end of the line.
    expect(last.compareDocumentPosition(remove!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("a long department name doesn't push delete off the row", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });
    const [name] = await screen.findAllByRole("textbox", { name: "Department name" });
    const long = "x".repeat(60);
    await user.clear(name!);
    await user.type(name!, long);
    expect(name).toHaveAttribute("title", long);
    expect(screen.getByRole("button", { name: `Remove ${long}` })).toBeInTheDocument();
  });
});

describe("SettingsPage: explanations behind ?", () => {
  it("voice and greeting: explanations sit behind ?, the name hint stays", async () => {
    mockTenantApi();
    renderSettings({ page: "receptionist" });
    expect(await screen.findByText("Leave empty for no name.")).toBeVisible();
    expect(screen.getByRole("button", { name: "More about Reduce background noise on callers' audio" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Reduce background noise on callers' audio" })).toHaveAccessibleDescription(
      /Steady sounds like air conditioning/,
    );
  });
});

describe("SettingsPage: return calls", () => {
  it("puts the server's word about the phone system's sign-in on the switch", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "return_calls_enabled"], msg: "The phone system refused the sign-in", type: "value_error" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings({ page: "call-timing" });

    const box = await screen.findByRole("checkbox", { name: /Put callers returning a missed call through/ });
    await user.click(box);
    await user.click(saveButton());
    await waitFor(() => expect(box).toHaveAccessibleDescription(/The phone system refused the sign-in/));
    expect(box).toHaveAttribute("aria-invalid", "true");
  });
});

describe("SettingsPage: Allow branding", () => {
  it("the super admin can allow branding for an organisation", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin"), page: "phone-system" });

    const box = await screen.findByRole("checkbox", { name: "Allow branding" });
    expect(box).not.toBeChecked();
    await user.click(box);
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ branding_allowed: true });
  });

  it("an owner does not see it", async () => {
    mockTenantApi();
    renderSettings({ me: makeMe("owner"), page: "phone-system" });
    await screen.findByLabelText("PBX host / IP");
    expect(screen.queryByRole("checkbox", { name: "Allow branding" })).not.toBeInTheDocument();
  });
});

describe("SettingsPage: staff directory list", () => {
  const ANN = { name: "Ann Lee", extension: "1001", department: "billing", email: "ann@x.com" };
  const BOB = { name: "Bob Ray", extension: "1002", department: "support", email: null };
  const CY = { name: "Cy Young", extension: "1003", department: null, email: "cy@x.com" };
  const staffSection = () => screen.findByRole("region", { name: "Staff directory" });
  const names = (staff: HTMLElement) =>
    within(staff)
      .getAllByRole("textbox", { name: "Name" })
      .map((el) => (el as HTMLInputElement).value);
  const rowOf = (staff: HTMLElement, name: string) =>
    within(staff)
      .getAllByRole("textbox", { name: "Name" })
      .find((el) => (el as HTMLInputElement).value === name)!
      .closest("li")!;

  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("edits the person on screen while a find narrows the list to the third", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB, CY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.type(within(staff).getByRole("searchbox", { name: "Find a person" }), "cy");
    expect(names(staff)).toEqual(["Cy Young"]);
    expect(within(staff).getAllByRole("status")[0]).toHaveTextContent("Showing 1 of 3");

    const name = within(staff).getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "Cyrus Young");
    await user.click(within(staff).getByRole("button", { name: "Clear" }));
    expect(names(staff)).toEqual(["Ann Lee", "Bob Ray", "Cyrus Young"]);

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([ANN, BOB, { ...CY, name: "Cyrus Young" }]);
  });

  it("filters by department, PIN, email and warning", async () => {
    mockTenantApi({
      tenant: makeTenant({ staff_directory: [ANN, BOB, { ...CY, extension: "1001" }], staff_with_pin: ["Bob Ray"] }),
    });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.click(within(staff).getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("checkbox", { name: "Support" }));
    expect(names(staff)).toEqual(["Bob Ray"]);
    await user.click(screen.getByRole("checkbox", { name: "Support" }));
    await user.click(screen.getByRole("checkbox", { name: "No email" }));
    expect(names(staff)).toEqual(["Bob Ray"]);
    await user.click(screen.getByRole("checkbox", { name: "No email" }));
    await user.click(screen.getByRole("checkbox", { name: "Has a warning" }));
    expect(names(staff)).toEqual(["Ann Lee", "Cy Young"]);
    await user.click(screen.getByRole("checkbox", { name: "Has a warning" }));
    await user.click(screen.getByRole("checkbox", { name: "PIN set" }));
    expect(names(staff)).toEqual(["Bob Ray"]);
  });

  it("shows a hidden row that has an error on Save, and focuses the field that is wrong", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB, CY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    // Changed without leaving the field, so it isn't checked (and shown) until Save.
    fireEvent.change(within(rowOf(staff, "Cy Young")).getByRole("textbox", { name: "Extension" }), { target: { value: "" } });
    await user.type(within(staff).getByRole("searchbox", { name: "Find a person" }), "ann");
    expect(names(staff)).toEqual(["Ann Lee"]);

    await user.click(saveButton());
    const extension = await waitFor(() => {
      const box = within(rowOf(staff, "Cy Young")).getByRole("textbox", { name: "Extension" });
      expect(box).toHaveFocus();
      return box;
    });
    expect(extension).toBeInvalid();
    expect(within(rowOf(staff, "Cy Young")).getByText("Enter an extension.")).toBeInTheDocument();
    expect(puts).toHaveLength(0);
  });

  it("clears the find box and filters on Add person, then focuses the new row", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB, CY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    const find = within(staff).getByRole("searchbox", { name: "Find a person" });
    await user.type(find, "ann");
    await user.click(within(staff).getByRole("button", { name: "Add person" }));

    expect(find).toHaveValue("");
    await waitFor(() => expect(names(staff)).toHaveLength(4));
    await waitFor(() => expect(within(rowOf(staff, "")).getByRole("textbox", { name: "Name" })).toHaveFocus());
  });

  it("does not save the form on Enter in the find box", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.type(within(staff).getByRole("textbox", { name: "Extension" }), "5");
    await user.type(within(staff).getByRole("searchbox", { name: "Find a person" }), "ann{Enter}");
    expect(puts).toHaveLength(0);
  });

  it("has a PIN key button that says PIN set or No PIN, and a warning icon named by the warning", async () => {
    mockTenantApi({
      tenant: makeTenant({
        staff_directory: [ANN, BOB, { ...CY, extension: "1001" }],
        staff_with_pin: ["Ann Lee"],
      }),
    });
    renderSettings({ page: "staff" });

    const staff = await staffSection();
    const shared = "Ann Lee and Cy Young share extension 1001, so the receptionist asks which of them is calling.";
    const ann = rowOf(staff, "Ann Lee");
    expect(within(ann).getByRole("button", { name: "Change or remove the dial-out PIN for Ann Lee" })).toHaveAccessibleDescription("PIN set");
    expect(within(ann).getByRole("img", { name: shared })).toBeInTheDocument();
    const bob = rowOf(staff, "Bob Ray");
    expect(within(bob).getByRole("button", { name: "Set the dial-out PIN for Bob Ray" })).toHaveAccessibleDescription("No PIN");
    expect(within(bob).queryByRole("img", { name: /share extension/ })).not.toBeInTheDocument();
    expect(within(rowOf(staff, "Cy Young")).getByRole("img", { name: shared })).toBeInTheDocument();
    // The summary stays at the bottom too.
    expect(screen.getByText("Check these extensions")).toBeInTheDocument();
  });

  it("checks an email address, and that no one else has it", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    const email = within(rowOf(staff, "Bob Ray")).getByRole("textbox", { name: "Email" });
    await user.type(email, "nope");
    await user.tab();
    expect(await within(staff).findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(email).toBeInvalid();

    await user.clear(email);
    await user.type(email, "ANN@x.com");
    await user.tab();
    expect(await within(staff).findByText("ANN@x.com is already used by Ann Lee.")).toBeInTheDocument();
    await user.click(saveButton());
    expect(puts).toHaveLength(0);

    await user.clear(email);
    await user.type(email, "bob@x.com");
    await user.tab();
    await waitFor(() => expect(within(staff).queryByText(/already used by/)).not.toBeInTheDocument());
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([ANN, { ...BOB, email: "bob@x.com" }]);
  });

  it("keeps every existing email when saving after an unrelated edit", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB, CY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    const extension = within(rowOf(staff, "Bob Ray")).getByRole("textbox", { name: "Extension" });
    await user.clear(extension);
    await user.type(extension, "2002");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory?.map((p) => p.email)).toEqual(["ann@x.com", null, "cy@x.com"]);
  });

  it("shows the list sorted by a column, and still saves it in the saved order", async () => {
    const ZED = { name: "Zed Ng", extension: "1010", department: null, email: null };
    const AMY = { name: "Amy Fox", extension: "1011", department: null, email: null };
    const MIA = { name: "Mia Poe", extension: "1012", department: null, email: null };
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [ZED, AMY, MIA] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    expect(names(staff)).toEqual(["Zed Ng", "Amy Fox", "Mia Poe"]);
    // The wide-screen headings and the narrow-screen strip both render in jsdom: use the first.
    await user.click(within(staff).getAllByRole("button", { name: "Name" })[0]!);
    expect(names(staff)).toEqual(["Amy Fox", "Mia Poe", "Zed Ng"]);
    expect(within(staff).getAllByText("Sorted by Name, A to Z").length).toBeGreaterThan(0);
    await user.click(within(staff).getAllByRole("button", { name: "Name" })[0]!);
    expect(names(staff)).toEqual(["Zed Ng", "Mia Poe", "Amy Fox"]);

    const extension = within(rowOf(staff, "Amy Fox")).getByRole("textbox", { name: "Extension" });
    await user.clear(extension);
    await user.type(extension, "1099");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([ZED, { ...AMY, extension: "1099" }, MIA]);
  });
});

describe("SettingsPage: staff directory list, fix round 1", () => {
  const ALI = { name: "Ali Noor", extension: "1001", department: null, email: null };
  const BOB = { name: "Bob Ray", extension: "1002", department: null, email: null };
  const staffSection = () => screen.findByRole("region", { name: "Staff directory" });
  const names = (staff: HTMLElement) =>
    within(staff)
      .getAllByRole("textbox", { name: "Name" })
      .map((el) => (el as HTMLInputElement).value);

  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("keeps the row being edited, and its focus, until focus leaves it", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ALI, BOB] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.type(within(staff).getByRole("searchbox", { name: "Find a person" }), "ali");
    expect(names(staff)).toEqual(["Ali Noor"]);

    const name = within(staff).getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "Omar");
    expect(names(staff)).toEqual(["Omar"]);
    expect(name).toHaveFocus();

    await user.click(within(staff).getByRole("searchbox", { name: "Find a person" }));
    await waitFor(() => expect(within(staff).queryByDisplayValue("Omar")).not.toBeInTheDocument());
  });

  it("shows the warning text when the warning icon takes focus", async () => {
    mockTenantApi({
      tenant: makeTenant({ staff_directory: [ALI, { ...BOB, extension: "1001" }] }),
    });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    const shared = "Ali Noor and Bob Ray share extension 1001, so the receptionist asks which of them is calling.";
    const icon = within(staff).getAllByRole("img", { name: shared })[0]!;
    expect(icon).toHaveAttribute("tabindex", "0");
    await user.click(within(staff).getAllByRole("textbox", { name: "Email" })[0]!);
    await user.tab();
    expect(icon).toHaveFocus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent(shared);
  });
});

describe("SettingsPage: find, filter and sort departments", () => {
  const tenant = () =>
    makeTenant({
      department_extensions: { billing: "1001", sales: "1003", support: "1002" },
      department_options: {
        billing: { transfer: "cold", notes_email: "", send_notes: "never" },
        sales: { transfer: "warm", notes_email: "sales@acme.test", send_notes: "always" },
      },
      waiting_audio: {
        default: { source: "tone", track: null, file_id: null, messages: [], message_every: 45 },
        departments: { sales: { source: "silence", track: null, file_id: null, messages: false } },
      },
    });
  const names = () => screen.getAllByRole("textbox", { name: "Department name" }).map((el) => (el as HTMLInputElement).value);
  const pick = async (user: UserEvent, option: string) => {
    await user.click(screen.getByRole("button", { name: /^Filter/ }));
    // Focus leaving a row releases its held order a frame later.
    await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
    await user.click(await screen.findByRole("checkbox", { name: option }));
  };

  it("the Warm filter shows only the warm departments", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });
    expect(names()).toEqual(["billing", "sales", "support"]);

    await pick(user, "Warm");
    expect(names()).toEqual(["sales", "support"]);
    expect(screen.getByText("Showing 2 of 3")).toBeInTheDocument();
  });

  it("editing a filtered department edits that one, and saves the form's own order", async () => {
    const { puts } = mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });

    await pick(user, "Warm");
    // Sorted by extension, descending: the order on screen is no longer the form's.
    await user.click(screen.getByRole("button", { name: "Extension" }));
    await user.click(screen.getByRole("button", { name: "Extension" }));
    expect(names()).toEqual(["sales", "support"]);
    const extension = screen.getAllByRole("textbox", { name: "Extension" })[1]!;
    await user.clear(extension);
    await user.type(extension, "1999");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ billing: "1001", sales: "1003", support: "1999" });
  });

  it("Add department clears the view so the new row shows", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });

    await pick(user, "Warm");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Add department" }));
    expect(names()).toHaveLength(4);
    expect(screen.queryByText(/^Showing /)).toBeNull();
    expect(screen.getAllByRole("textbox", { name: "Department name" })[3]).toHaveFocus();
  });

  it("has its own waiting audio uses the organisation's waiting-audio settings", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });

    await pick(user, "Has its own waiting audio");
    expect(names()).toEqual(["sales"]);
    await user.click(screen.getByRole("checkbox", { name: "Has its own waiting audio" }));
    await user.click(screen.getByRole("checkbox", { name: "Uses the organisation's" }));
    expect(names()).toEqual(["billing", "support"]);
  });

  it("finds by name, extension or notes email", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    const find = await screen.findByRole("searchbox", { name: "Find a department" });

    await user.type(find, "SALES@acme");
    expect(names()).toEqual(["sales"]);
    await user.clear(find);
    await user.type(find, "1002");
    expect(names()).toEqual(["support"]);
  });

  it("a row with an error shows even when the filter hides it", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });

    // Billing (cold) gets a bad notes email, then the Warm filter would hide it: its error keeps it on show.
    const email = screen.getAllByRole("textbox", { name: /^Notes email for / })[0]!;
    await user.type(email, "not-an-email");
    await user.click(saveButton());
    await waitFor(() => expect(email).toHaveAttribute("aria-invalid", "true"));
    await pick(user, "Warm");
    expect(names()).toEqual(["sales", "support", "billing"]);
    // Fixed, and it is filtered out like any other cold department.
    await user.keyboard("{Escape}");
    const fix = screen.getByRole("textbox", { name: "Notes email for billing" });
    await user.clear(fix);
    await user.type(fix, "billing@acme.test");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    await waitFor(() => expect(names()).toEqual(["sales", "support"]));
  });

  const frame = () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  const nameInput = (value: string) =>
    screen.getAllByRole("textbox", { name: "Department name" }).find((el) => (el as HTMLInputElement).value === value)!;
  const renameTo = async (user: UserEvent, from: string, to: string) => {
    const input = nameInput(from);
    await user.clear(input);
    await user.type(input, to);
    return input;
  };

  it("holds the order while you edit, and keeps it when you click text inside the list", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    const find = await screen.findByRole("searchbox", { name: "Find a department" });
    await user.click(screen.getByRole("button", { name: "Department name" }));
    await pick(user, "Warm");
    await user.keyboard("{Escape}");
    expect(names()).toEqual(["sales", "support"]);

    // Support would sort first as "alpha", but not while it is being edited.
    const input = await renameTo(user, "support", "alpha");
    expect(names()).toEqual(["sales", "alpha"]);
    // Text that can't take focus: focus drops to the page, but the click was inside the list.
    await user.click(input.closest("li")!);
    await frame();
    await frame();
    expect(names()).toEqual(["sales", "alpha"]);

    await user.click(find);
    await waitFor(() => expect(names()).toEqual(["alpha", "sales"]));
  });

  it("tabbing from row to row doesn't reorder, and leaving the list re-applies the order", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    const find = await screen.findByRole("searchbox", { name: "Find a department" });
    expect(names()).toEqual(["billing", "sales", "support"]);
    await user.click(screen.getByRole("button", { name: "Department name" }));

    // Billing becomes "zeta", last by name, but it keeps its place while focus stays in the list.
    await renameTo(user, "billing", "zeta");
    for (let i = 0; i < 30 && document.activeElement !== nameInput("sales"); i++) await user.tab();
    expect(nameInput("sales")).toHaveFocus();
    await frame();
    await frame();
    expect(names()).toEqual(["zeta", "sales", "support"]);

    await user.click(find);
    await waitFor(() => expect(names()).toEqual(["sales", "support", "zeta"]));
  });

  it("a renamed department keeps its own waiting audio until saved; a new row has none", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    const find = await screen.findByRole("searchbox", { name: "Find a department" });
    await pick(user, "Has its own waiting audio");
    await user.keyboard("{Escape}");
    expect(names()).toEqual(["sales"]);

    await renameTo(user, "sales", "sales_team");
    await user.click(find);
    await frame();
    expect(names()).toEqual(["sales_team"]);

    // A new row (Add clears the view) isn't in the filter, whatever it's called.
    await user.click(screen.getByRole("button", { name: "Add department" }));
    await user.type(screen.getAllByRole("textbox", { name: "Department name" })[3]!, "sales");
    await pick(user, "Has its own waiting audio");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(names()).toEqual(["sales_team"]));
  });

  it("sorts by name and says so", async () => {
    mockTenantApi({ tenant: tenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });
    const header = screen.getByRole("columnheader", { name: /Department name/ });
    expect(header).toHaveAttribute("aria-sort", "none");

    await user.click(within(header).getByRole("button"));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    await user.click(within(header).getByRole("button"));
    expect(names()).toEqual(["support", "sales", "billing"]);
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByText("Sorted by Department name, Z to A")).toBeInTheDocument();
  });
});

describe("SettingsPage: people lists, fix round 2", () => {
  const frame = () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  const staffSection = () => screen.findByRole("region", { name: "Staff directory" });
  const names = (staff: HTMLElement) =>
    within(staff)
      .getAllByRole("textbox", { name: "Name" })
      .map((el) => (el as HTMLInputElement).value);
  const nameOf = (staff: HTMLElement, value: string) =>
    within(staff)
      .getAllByRole("textbox", { name: "Name" })
      .find((el) => (el as HTMLInputElement).value === value)!;
  const ANN = { name: "Ann Lee", extension: "1001", department: "billing", email: "ann@x.com" };
  const BOB = { name: "Bob Ray", extension: "1002", department: "support", email: null };
  const CY = { name: "Cy Young", extension: "1003", department: null, email: "cy@x.com" };

  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("staff: tabbing from row to row doesn't reorder, and leaving the list re-applies the order", async () => {
    const ZED = { name: "Zed Ng", extension: "1010", department: null, email: null };
    const AMY = { name: "Amy Fox", extension: "1011", department: null, email: null };
    const MIA = { name: "Mia Poe", extension: "1012", department: null, email: null };
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ZED, AMY, MIA] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.click(within(staff).getAllByRole("button", { name: "Name" })[0]!);
    expect(names(staff)).toEqual(["Amy Fox", "Mia Poe", "Zed Ng"]);

    const amy = nameOf(staff, "Amy Fox");
    await user.clear(amy);
    await user.type(amy, "Zzz");
    for (let i = 0; i < 30 && document.activeElement !== nameOf(staff, "Mia Poe"); i++) await user.tab();
    expect(nameOf(staff, "Mia Poe")).toHaveFocus();
    await frame();
    await frame();
    expect(names(staff)).toEqual(["Zzz", "Mia Poe", "Zed Ng"]);

    await user.click(within(staff).getByRole("searchbox", { name: "Find a person" }));
    await waitFor(() => expect(names(staff)).toEqual(["Mia Poe", "Zed Ng", "Zzz"]));
  });

  it("staff: typing in the find box doesn't pull focus into a hidden row that has an error", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, BOB, CY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    fireEvent.change(within(staff).getAllByRole("textbox", { name: "Extension" })[2]!, { target: { value: "" } });
    await user.click(saveButton());
    await waitFor(() => expect(within(staff).getByText("Enter an extension.")).toBeInTheDocument());

    const find = within(staff).getByRole("searchbox", { name: "Find a person" });
    await user.click(find);
    await frame();
    await user.type(find, "ann");
    await frame();
    expect(find).toHaveValue("ann");
    expect(find).toHaveFocus();
    expect(names(staff)).toEqual(["Ann Lee", "Cy Young"]);
  });

  it("staff: opens in the saved order, and Saved order brings it back", async () => {
    const ZED = { name: "Zed Ng", extension: "1010", department: null, email: null };
    const AMY = { name: "Amy Fox", extension: "1011", department: null, email: null };
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ZED, AMY] }) });
    const { user } = renderSettings({ page: "staff" });

    const staff = await staffSection();
    await user.click(within(staff).getAllByRole("button", { name: "Name" })[0]!);
    expect(names(staff)).toEqual(["Amy Fox", "Zed Ng"]);
    await user.click(within(staff).getByRole("button", { name: "Saved order" }));
    expect(names(staff)).toEqual(["Zed Ng", "Amy Fox"]);
  });

  it("staff: the warning icon has a phone-sized hit area", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [ANN, { ...BOB, extension: "1001" }] }) });
    renderSettings({ page: "staff" });
    const staff = await staffSection();
    const icon = within(staff).getAllByRole("img", { name: /share extension 1001/ })[0]!;
    expect(icon.className).toContain("pointer-coarse:after:-inset-2.5");
  });

  const deptTenant = () =>
    makeTenant({
      department_extensions: { billing: "1001", sales: "1003", support: "1002" },
      department_options: {
        billing: { transfer: "cold", notes_email: "", send_notes: "never" },
        sales: { transfer: "warm", notes_email: "sales@acme.test", send_notes: "always" },
      },
    });
  const deptNames = () => screen.getAllByRole("textbox", { name: "Department name" }).map((el) => (el as HTMLInputElement).value);

  it("departments: Enter in the find box doesn't save the form", async () => {
    const { puts } = mockTenantApi({ tenant: deptTenant() });
    const { user } = renderSettings({ page: "departments" });
    const find = await screen.findByRole("searchbox", { name: "Find a department" });
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[0]!, "5");
    await user.type(find, "sales{Enter}");
    await frame();
    expect(puts).toHaveLength(0);
  });

  it("departments: opens in the saved order, and Saved order brings it back", async () => {
    mockTenantApi({ tenant: deptTenant() });
    const { user } = renderSettings({ page: "departments" });
    await screen.findByRole("searchbox", { name: "Find a department" });
    expect(screen.getByRole("columnheader", { name: /Department name/ })).toHaveAttribute("aria-sort", "none");

    await user.click(screen.getByRole("button", { name: "Department name" }));
    await user.click(screen.getByRole("button", { name: "Department name" }));
    expect(deptNames()).toEqual(["support", "sales", "billing"]);
    await user.click(screen.getByRole("button", { name: "Saved order" }));
    expect(deptNames()).toEqual(["billing", "sales", "support"]);
  });
});

describe("SettingsPage: uploading lists (#51)", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: "billing", email: null };
  const MIA = { name: "Mia Park", extension: "1030", department: "support", email: null };
  const staffSection = () => screen.findByRole("region", { name: "Staff directory" });

  it("gives someone who can change the lists an Upload list button on Staff and Departments", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const staff = renderSettings({ me: makeMe("manager"), page: "staff" });
    expect(within(await staffSection()).getByRole("button", { name: "Upload list" })).toBeEnabled();
    staff.unmount();

    renderSettings({ me: makeMe("manager"), page: "departments" });
    const departments = await screen.findByRole("region", { name: "Departments" });
    expect(within(departments).getByRole("button", { name: "Upload list" })).toBeEnabled();
  });

  it("shows no upload to a staff member", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    renderSettings({ me: makeMe("staff"), page: "staff" });
    await screen.findByRole("navigation", { name: "Settings" });
    expect(screen.queryByRole("button", { name: "Upload list" })).not.toBeInTheDocument();
  });

  it("still offers Upload when there are no staff yet", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [] }) });
    renderSettings({ me: makeMe("manager"), page: "staff" });
    expect(within(await staffSection()).getByRole("button", { name: "Upload list" })).toBeEnabled();
  });

  it("turns Upload off after an edit, and says to save or discard first", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ page: "staff" });
    const staff = await staffSection();
    expect(within(staff).getByRole("button", { name: "Upload list" })).toBeEnabled();
    await user.type(within(staff).getByRole("textbox", { name: "Extension" }), "9");
    expect(within(staff).getByRole("button", { name: "Upload list" })).toBeDisabled();
    expect(within(staff).getByText("Save or discard your changes first.")).toBeInTheDocument();
  });

  it("shows the new person after Apply, without a reload, and leaves the form clean", async () => {
    let applied = false;
    mockTenantApi({ get: () => HttpResponse.json(makeTenant({ staff_directory: applied ? [JOHN, MIA] : [JOHN] })) });
    server.use(
      http.post("/api/tenants/:id/imports/staff/preview", () =>
        HttpResponse.json({
          rows: [{ line: 2, status: "new", reason: null, values: { Name: "Mia Park", Extension: "1030", Department: "support", Email: "" } }],
          counts: { new: 1, update: 0, same: 0, error: 0 },
          over_limit: 0,
        }),
      ),
      http.post("/api/tenants/:id/imports/staff/apply", () => {
        applied = true;
        return HttpResponse.json({ added: 1, updated: 0, skipped: 0, errors: [] });
      }),
    );
    const { user } = renderSettings({ page: "staff" });
    const staff = await staffSection();
    expect(within(staff).queryByDisplayValue("Mia Park")).not.toBeInTheDocument();
    await user.click(within(staff).getByRole("button", { name: "Upload list" }));
    await user.upload(await screen.findByLabelText(/choose a file/i), testFile(["Name,Extension\nMia Park,1030\n"], "s.csv", "text/csv"));
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    expect(await within(staff).findByDisplayValue("Mia Park")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
  });

  it("downloads only the rows the find box leaves", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, MIA] }) });
    const blobs: Blob[] = [];
    URL.createObjectURL = vi.fn((b: Blob) => {
      blobs.push(b);
      return "blob:x";
    });
    URL.revokeObjectURL = vi.fn();
    const { user } = renderSettings({ page: "staff" });
    const staff = await staffSection();
    await user.type(within(staff).getByRole("searchbox", { name: "Find a person" }), "Mia");
    await user.click(within(staff).getByRole("button", { name: "Download" }));
    await user.click(await screen.findByRole("menuitem", { name: "Shown rows (CSV)" }));
    await waitFor(() => expect(blobs).toHaveLength(1));
    const text = await new Promise<string>((resolve) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result));
      r.readAsText(blobs[0]!);
    });
    expect(text.replace("\uFEFF", "")).toBe("Name,Extension,Department,Email\r\nMia Park,1030,support,\r\n");
  });
});

describe("SettingsPage: uploading departments (#51)", () => {
  it("shows the new department after Apply and leaves the form clean", async () => {
    let applied = false;
    mockTenantApi({
      get: () =>
        HttpResponse.json(
          makeTenant({ department_extensions: applied ? { billing: "1001", support: "1002", sales: "1003" } : { billing: "1001", support: "1002" } }),
        ),
    });
    server.use(
      http.post("/api/tenants/:id/imports/departments/preview", () =>
        HttpResponse.json({
          rows: [{ line: 2, status: "new", reason: null, values: { Name: "sales", Extension: "1003", Transfer: "", "Notes email": "" } }],
          counts: { new: 1, update: 0, same: 0, error: 0 },
          over_limit: 0,
        }),
      ),
      http.post("/api/tenants/:id/imports/departments/apply", () => {
        applied = true;
        return HttpResponse.json({ added: 1, updated: 0, skipped: 0, errors: [] });
      }),
    );
    const { user } = renderSettings({ page: "departments" });
    const departments = await screen.findByRole("region", { name: "Departments" });
    expect(within(departments).queryByDisplayValue("sales")).not.toBeInTheDocument();
    await user.click(within(departments).getByRole("button", { name: "Upload list" }));
    await user.upload(await screen.findByLabelText(/choose a file/i), testFile(["Name,Extension\nsales,1003\n"], "d.csv", "text/csv"));
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    expect(await within(departments).findByDisplayValue("sales")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
  });
});

describe("SettingsPage: the staff directory without PINs (settings.staff)", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: null };
  const clerk = () => withCaps(makeMe("receptionist"), { add: ["settings.staff"] });

  it("shows a receptionist with the extra the staff page, editable, with no PIN buttons or PIN filter", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    renderSettings({ me: clerk(), page: "staff" });

    const staff = await screen.findByRole("region", { name: "Staff directory" });
    const name = await within(staff).findByDisplayValue("John Smith");
    expect(name).toBeEnabled();
    expect(within(staff).getByRole("textbox", { name: "Email" })).toBeEnabled();
    expect(within(staff).queryByRole("button", { name: /dial-out PIN/ })).not.toBeInTheDocument();
    expect(screen.queryByText("PIN set")).not.toBeInTheDocument();
    expect(screen.queryByText("No PIN")).not.toBeInTheDocument();
    expect(screen.getByText(/Renaming someone removes their PIN\./)).toBeInTheDocument();
    expect(within(staff).getByRole("button", { name: /Upload list/ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Staff recognition" })).not.toBeInTheDocument();
  });

  it("offers the PIN buttons to someone who manages dialling out", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    renderSettings({ me: makeMe("admin"), page: "staff" });
    const staff = await screen.findByRole("region", { name: "Staff directory" });
    expect(await within(staff).findByRole("button", { name: "Set the dial-out PIN for John Smith" })).toBeInTheDocument();
  });

  it("shows a manager, who edits departments, no PIN buttons", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    renderSettings({ me: makeMe("manager"), page: "staff" });
    expect(await screen.findByDisplayValue("John Smith")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /dial-out PIN/ })).not.toBeInTheDocument();
  });

  it("keeps the Departments page and the phone system closed to them", async () => {
    mockTenantApi();
    renderSettings({ me: clerk(), page: "departments" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });

  it("refuses the staff page to a receptionist without it", async () => {
    mockTenantApi();
    renderSettings({ me: makeMe("receptionist"), page: "staff" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });
});

describe("SettingsPage: staff list for someone who sees nothing else of the organisation", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: null };
  const clerk = () => withCaps(makeMe("receptionist"), { add: ["settings.staff"] });
  // What the API sends them: the staff list and the department names, the rest blank.
  const blankTenant = () =>
    makeTenant({
      staff_directory: [JOHN],
      pbx_host: "",
      pbx_port: 0,
      ami_username: "",
      ai_persona_prompt: "",
      ai_fallback_extension: "",
      subdomain: "",
      department_extensions: {},
    });

  it("saves an email, sending only the staff list, though the other cards are blank", async () => {
    const { puts } = mockTenantApi({ tenant: blankTenant() });
    const { user } = renderSettings({ me: clerk(), page: "staff" });
    const staff = await screen.findByRole("region", { name: "Staff directory" });
    await user.type(await within(staff).findByRole("textbox", { name: "Email" }), "john@example.com");
    await user.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toEqual({ staff_directory: [{ ...JOHN, email: "john@example.com" }] });
  });

  it("warns that renaming may remove a PIN they can't see", async () => {
    mockTenantApi({ tenant: blankTenant() });
    const { user } = renderSettings({ me: clerk(), page: "staff" });
    const staff = await screen.findByRole("region", { name: "Staff directory" });
    const name = await within(staff).findByDisplayValue("John Smith");
    expect(screen.queryByText(/Renaming may remove this person's dial-out PIN/)).not.toBeInTheDocument();
    await user.clear(name);
    await user.type(name, "John Smyth");
    expect(await screen.findByText("Renaming may remove this person's dial-out PIN, if they have one.")).toBeInTheDocument();
  });

  it("does not say it to someone who sees PINs", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings({ me: makeMe("admin"), page: "staff" });
    const name = await screen.findByDisplayValue("John Smith");
    await user.clear(name);
    await user.type(name, "John Smyth");
    expect(screen.queryByText(/Renaming may remove this person's dial-out PIN/)).not.toBeInTheDocument();
  });
});

describe("SettingsPage: who calls can be emailed to (settings.sharing)", () => {
  const CHOICES = ["Nobody on the staff directory", "Staff at your own domains", "Everyone on the staff directory"];
  const WARNING = "Anyone who can edit the staff directory can then choose where a call goes.";
  const card = () => screen.findByRole("region", { name: "Who calls can be emailed to" });
  const choice = (within_: HTMLElement, name: string) => within(within_).getByRole("radio", { name: new RegExp(`^${name}`) });

  it("shows an admin three plain choices, the saved one ticked, and saves a change", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_share_mode: "domains" }) });
    const { user } = renderSettings({ page: "staff" });
    const sharing = await card();
    const radios = within(sharing).getAllByRole("radio");
    expect(radios.map((r) => r.getAttribute("value"))).toEqual(["off", "domains", "anyone"]);
    for (const name of CHOICES) expect(choice(sharing, name)).toBeInTheDocument();
    expect(choice(sharing, "Staff at your own domains")).toBeChecked();
    expect(choice(sharing, "Staff at your own domains")).toHaveAccessibleDescription(/never Gmail, Outlook or another public provider/);
    expect(choice(sharing, "Nobody on the staff directory")).toHaveAccessibleDescription(/Calls can be emailed to members only\./);
    // The wider choice says what it means before it's picked.
    expect(choice(sharing, "Everyone on the staff directory")).toHaveAccessibleDescription(new RegExp(WARNING));
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();

    await user.click(choice(sharing, "Everyone on the staff directory"));
    expect(choice(sharing, "Everyone on the staff directory")).toBeChecked();
    await user.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toMatchObject({ staff_share_mode: "anyone" });
    expect(await screen.findByText(SAVED)).toBeInTheDocument();
  });

  it("isn't sent from another page's save, so a tab opened before someone changed it can't put it back", async () => {
    // This tab loaded "domains"; meanwhile someone else chose "anyone". Saving Opening hours here leaves it alone.
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_share_mode: "domains" }) });
    const { user } = renderSettings({ page: "hours" });
    await user.selectOptions(await screen.findByLabelText("Time zone"), "Asia/Dubai");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ time_zone: "Asia/Dubai" });
    expect(puts[0]).not.toHaveProperty("staff_share_mode");
  });

  it("starts from the organisation's saved choice", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_share_mode: "off" }) });
    renderSettings({ page: "staff" });
    expect(choice(await card(), "Nobody on the staff directory")).toBeChecked();
  });

  it("is hidden from a Manager, who edits the staff list, and their save leaves it alone", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [{ name: "John Smith", extension: "1023", department: null }] }) });
    const { user } = renderSettings({ me: makeMe("manager"), page: "staff" });
    const name = await screen.findByDisplayValue("John Smith");
    expect(screen.queryByRole("region", { name: "Who calls can be emailed to" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Everyone on the staff directory/ })).not.toBeInTheDocument();
    await user.clear(name);
    await user.type(name, "John Smyth");
    await user.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).not.toHaveProperty("staff_share_mode");
  });

  it("is hidden from someone given only Manage staff directory", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [{ name: "John Smith", extension: "1023", department: null }] }) });
    renderSettings({ me: withCaps(makeMe("receptionist"), { add: ["settings.staff"] }), page: "staff" });
    await screen.findByDisplayValue("John Smith");
    expect(screen.queryByRole("region", { name: "Who calls can be emailed to" })).not.toBeInTheDocument();
  });

  it("opens the Staff page with only this card for someone given just this permission, and saves only it", async () => {
    // What the API sends them: the setting, and nothing else of the organisation.
    const tenant = makeTenant({
      staff_share_mode: "domains", staff_directory: [], department_extensions: {}, pbx_host: "", pbx_port: 0,
      ami_username: "", ai_persona_prompt: "", ai_fallback_extension: "", subdomain: "",
    });
    const { puts } = mockTenantApi({ tenant });
    const me = withCaps(makeMe("receptionist"), { add: ["settings.sharing"] });
    const { user } = renderSettings({ me, page: "staff" });
    const sharing = await card();
    expect(screen.queryByRole("region", { name: "Staff directory" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Staff recognition" })).not.toBeInTheDocument();
    await user.click(choice(sharing, "Nobody on the staff directory"));
    await user.click(saveButton());
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toEqual({ staff_share_mode: "off" });
  });

  it("gives each choice a 44 px target on phones", async () => {
    setWidth(375);
    try {
      mockTenantApi();
      renderSettings({ page: "staff" });
      const sharing = await card();
      for (const radio of within(sharing).getAllByRole("radio")) expect(radio.closest("label")).toHaveClass("min-h-11");
    } finally {
      resetWidth();
    }
  });
});

describe("on phones: keyboards and the save bar", () => {
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  it("asks for the number or email keyboard on the department fields", async () => {
    mockTenantApi();
    renderSettings({ page: "departments" });
    expect(await screen.findByRole("textbox", { name: "Fallback extension" })).toHaveAttribute("inputmode", "numeric");
    for (const box of screen.getAllByRole("textbox", { name: "Extension" })) expect(box).toHaveAttribute("inputmode", "numeric");
    for (const box of screen.getAllByRole("textbox", { name: /^Notes email/ })) expect(box).toHaveAttribute("inputmode", "email");
  });

  it("asks for them on the staff fields too", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [{ name: "John Smith", extension: "1023", department: null, email: null }, { name: "Sam Lee", extension: "1024", department: null, email: null }] }) });
    renderSettings({ page: "staff" });
    await screen.findByRole("region", { name: "Staff directory" });
    for (const box of screen.getAllByRole("textbox", { name: "Extension" })) expect(box).toHaveAttribute("inputmode", "numeric");
    for (const box of screen.getAllByRole("textbox", { name: "Email" })) expect(box).toHaveAttribute("inputmode", "email");
  });

  it("makes the save bar's buttons 44 px tall, and only on phones", async () => {
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });
    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "9");
    expect(saveButton()).toHaveClass("min-h-11");
    expect(screen.getByRole("button", { name: "Discard" })).toHaveClass("min-h-11");
  });

  it("leaves them alone from 768 px", async () => {
    resetWidth();
    setWidth(1024);
    mockTenantApi();
    const { user } = renderSettings({ page: "departments" });
    await user.type(await screen.findByRole("textbox", { name: "Fallback extension" }), "9");
    expect(saveButton()).not.toHaveClass("min-h-11");
    expect(screen.getByRole("button", { name: "Discard" })).not.toHaveClass("min-h-11");
  });
});
