import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { toast } from "sonner";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { BoardRow } from "@/features/board/api";
import type { AiNotice, DepartmentOptions, Me, PbxTestResult, SmtpTestResult, Tenant, TenantUpdate } from "@/types/api";
import { SettingsHome, SettingsLayout } from "./SettingsLayout";
import { SettingsPage } from "./SettingsPage";

// As in the app: the page lives inside the one Settings area, with its menu.
const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { index: true, element: <SettingsHome /> },
      { path: "reception", element: <SettingsPage /> },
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

function renderSettings({ me = makeMe("admin"), path }: { me?: Me; path?: string } = {}) {
  const defaultPath = me.role === "super_admin" ? "/settings/reception?tenant_id=7" : "/settings/reception";
  return renderRoutes(routes, { me, path: path ?? defaultPath });
}

const saveButton = () => screen.getByRole("button", { name: "Save changes" });

describe("SettingsPage: which organisation", () => {
  it("shows an admin their organisation read-only, with no active checkbox", async () => {
    const { gets } = mockTenantApi();
    renderSettings();

    expect(await screen.findByRole("heading", { level: 1, name: "Acme Corp" })).toBeInTheDocument();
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
    renderSettings({ me: makeMe("super_admin"), path: "/settings/reception?tenant_id=9" });

    expect(await screen.findByLabelText("Organisation name")).toHaveValue("Globex");
    expect(gets).toEqual(["9"]);
    expect(screen.getByLabelText("Subdomain")).toHaveValue("acme");
    expect(screen.getByRole("checkbox", { name: "Organisation is active" })).toBeChecked();
    expect(screen.getByRole("link", { name: "Organisations" })).toHaveAttribute("href", "/settings/organisations");
    expect(screen.getByRole("heading", { level: 1, name: "Globex" })).toBeInTheDocument();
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

  it("opens the first organisation's reception settings when none is chosen yet", async () => {
    const { gets } = mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    renderSettings({ me: makeMe("super_admin"), path: "/settings/reception" });
    expect(await screen.findByRole("heading", { level: 1, name: "Globex" })).toBeInTheDocument();
    expect(gets).toEqual(["9"]);
  });

  it("keeps a link's field when a super admin lands on the first organisation, and focuses it", async () => {
    mockTenantApi({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { router } = renderSettings({ me: makeMe("super_admin"), path: "/settings/reception#call-ring_seconds" });
    await screen.findByRole("heading", { level: 1, name: "Globex" });
    expect(router.state.location.search).toBe("?tenant_id=9");
    expect(router.state.location.hash).toBe("#call-ring_seconds");
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveFocus());
  });

  it("lets a super admin switch organisation from the Settings menu", async () => {
    const globex = makeTenant({ id: 9, name: "Globex" });
    mockTenantApi();
    server.use(http.get("/api/tenants", () => HttpResponse.json([makeTenant(), globex])));
    const { user, router } = renderSettings({ me: makeMe("super_admin") });
    await screen.findByRole("heading", { level: 1, name: "Acme Corp" });
    await user.selectOptions(screen.getAllByLabelText("Organisation")[0]!, "Globex");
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

  it("opens at the section the address names, as the setup checklist links", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    mockTenantApi();
    renderSettings({ path: "/settings/reception#departments" });

    await screen.findByRole("heading", { level: 1, name: "Acme Corp" });
    await waitFor(() => expect(scroll.mock.contexts.map((el) => (el as Element).id)).toContain("departments"));
  });

  it("lists every section in the in-page nav", async () => {
    mockTenantApi();
    renderSettings();

    await screen.findByRole("heading", { level: 1, name: "Acme Corp" }); // the menu is there before the form
    const nav = screen.getByRole("navigation", { name: "Settings sections" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Organisation", "#organisation"],
      ["PBX connection", "#pbx"],
      ["AI receptionist", "#receptionist"],
      ["Call handling", "#call-handling"],
      ["Email notifications", "#notifications"],
      ["Departments", "#departments"],
      ["Staff", "#staff"],
      ["Opening hours", "#hours"],
      ["Data retention", "#retention"],
    ]);
    for (const link of links) {
      expect(document.getElementById(link.getAttribute("href")!.slice(1))).toBeInTheDocument();
    }
  });
});

describe("SettingsPage: saving", () => {
  it("never sends an admin's name, subdomain or status, nor a blank password", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
      time_zone: "UTC",
      opening_hours: null,
      retention_days: null,
      ring_seconds: 25,
      max_call_minutes: 30,
      silence_prompt_seconds: 15,
      silence_hangup_seconds: 30,
      dial_out_enabled: false,
      ai_fallback_extension: "100",
      notification_email: null,
      email_trigger: "all",
      email_include_transcript: false,
      department_extensions: { billing: "1001", support: "1002" },
      department_options: {},
      staff_directory: [],
    });
    // Nor the wiring (super admins only), nor an unchanged notice wording.
    for (const key of [
      "name", "subdomain", "is_active", "show_server_status", "ami_password", "smtp_host", "smtp_password",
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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    await user.selectOptions(await screen.findByLabelText("Time zone"), "Asia/Dubai");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    await waitFor(() => expect(meRequests).toBe(1));
  });

  it("keeps call history forever until an admin picks a period, and warns before old calls are deleted", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    const send = await screen.findByRole("button", { name: "Send a test email" });
    expect(send).toHaveAccessibleDescription("Goes to front-desk@acme.example.com.");
    await user.click(send);
    expect(await screen.findByText("The test email wasn't sent: No email server is set up.")).toBeInTheDocument();
  });

  it("changes call handling and refuses timings callers couldn't live with", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    renderSettings();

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

  it("sends a typed password, then clears the field after saving", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

    const subdomain = await screen.findByLabelText("Subdomain");
    await user.clear(subdomain);
    await user.type(subdomain, "Acme-HQ");
    expect(subdomain).toHaveValue("acme-hq");
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ name: "Acme Corp", subdomain: "acme-hq", is_active: true });
  });

  it("shows the save bar only while there are changes, and Discard restores the saved values", async () => {
    mockTenantApi();
    const { user } = renderSettings();

    const prompt = await screen.findByLabelText("Persona & instructions");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();

    await user.type(prompt, " Be brief.");
    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(prompt).toHaveValue("You are the receptionist for Acme Corp.");
    expect(screen.getAllByRole("textbox", { name: "Department name" }).map((i) => (i as HTMLInputElement).value)).toEqual([
      "billing",
      "support",
    ]);
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Reception settings" })).toHaveFocus();
  });

  it("shows a 422 for pbx_port under the port field and focuses it", async () => {
    mockTenantApi({
      put: () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "pbx_port"], msg: "Input should be less than or equal to 65535", type: "x" }] },
          { status: 422 },
        ),
    });
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    await user.type(await screen.findByLabelText("Fallback extension"), "1");
    await user.click(saveButton());

    const extension = screen.getAllByRole("textbox", { name: "Extension" })[1]!;
    await waitFor(() => expect(extension).toHaveAccessibleDescription("String should match pattern"));
    expect(extension).toHaveFocus();
  });

  it("shows a subdomain conflict (409) on the subdomain field", async () => {
    mockTenantApi({ put: () => HttpResponse.json({ detail: "Subdomain already in use" }, { status: 409 }) });
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings();

    await user.type(await screen.findByLabelText("Fallback extension"), "1");
    await user.click(saveButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your changes weren't saved");
    expect(alert).toHaveTextContent("The server hit a problem. Try again in a moment.");
    expect(screen.getByLabelText("Fallback extension")).toHaveValue("1001");
    expect(screen.getByText("You have unsaved changes")).toBeInTheDocument();
  });

  it("blocks the save on client-side errors and focuses the first one", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    const host = await screen.findByLabelText("PBX host / IP");
    await user.clear(host);
    await user.type(screen.getByLabelText("Fallback extension"), "x");
    await user.click(saveButton());

    expect(await screen.findByText("Enter the PBX host name or IP address.")).toBeInTheDocument();
    expect(screen.getByText("Use digits only, up to 15.")).toBeInTheDocument();
    expect(host).toHaveFocus();
    expect(puts).toHaveLength(0);
  });

  it("asks before leaving with unsaved changes", async () => {
    mockTenantApi();
    const { user } = renderSettings({ me: makeMe("super_admin") });

    await user.type(await screen.findByLabelText("AMI username"), "2");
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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    renderSettings({ me: makeMe("super_admin") });
    expect(await screen.findByRole("checkbox", { name: /Show server status/ })).toBeChecked();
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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("Too many tests. Wait a minute and try again.")).toBeInTheDocument();
  });
});

describe("SettingsPage: departments", () => {
  it("normalises a new department name on blur and focuses the new row", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    await user.click(await screen.findByRole("button", { name: "Add department" }));
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ billing: "1001", support: "1002" });
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);
  });

  it("asks before removing a saved department but not a new blank row", async () => {
    mockTenantApi();
    const { user } = renderSettings();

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
    renderSettings();

    expect(
      await screen.findByText("No departments yet. Callers who ask for a team go to the fallback extension."),
    ).toBeInTheDocument();
  });

  it("disables Add department at 50 rows", async () => {
    const fifty = Object.fromEntries(Array.from({ length: 50 }, (_, i) => [`team_${i}`, String(1000 + i)]));
    mockTenantApi({ tenant: makeTenant({ department_extensions: fifty }) });
    renderSettings();

    const add = await screen.findByRole("button", { name: "Add department" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription("You've reached the limit of 50 departments.");
  });
});

describe("SettingsPage: staff", () => {
  const JOHN = { name: "John Smith", extension: "1023", department: "billing" };
  const SAM = { name: "Sam Lee", extension: "1024", department: "support" };
  const staffSection = () => screen.findByRole("region", { name: "Staff" });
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

  it("adds a person and saves them, tidying the name", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    await departmentOf("John Smith");
    await user.click(screen.getByRole("button", { name: "Remove John Smith" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add person" })).toHaveFocus();

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([]);
  });

  it("offers the departments being edited, and None", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [{ ...JOHN, department: null }] }) });
    const { user } = renderSettings();

    const select = await departmentOf("John Smith");
    expect(select).toHaveDisplayValue("None");
    expect(optionsOf(select)).toEqual(["None", "Billing", "Support"]);

    await user.click(screen.getByRole("button", { name: "Add department" }));
    await user.type(screen.getAllByRole("textbox", { name: "Department name" })[2]!, "Sales Team");
    expect(optionsOf(select)).toEqual(["None", "Billing", "Support", "Sales team"]);
  });

  it("moves people with a renamed department", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings();

    const select = await departmentOf("John Smith");
    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "Accounts");
    // Half typed, nobody moves yet, and the person still shows where they are.
    expect(select).toHaveDisplayValue("Billing");
    await user.tab();
    expect(select).toHaveDisplayValue("Accounts");

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ accounts: "1001", support: "1002" });
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }]);
  });

  it("moves them when the rename is saved with Enter", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings();

    await departmentOf("John Smith");
    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "accounts{Enter}");

    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }]);
  });

  it("keeps people where they are while a renamed department clashes with another", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM] }) });
    const { user } = renderSettings();

    const john = await departmentOf("John Smith");
    const sam = await departmentOf("Sam Lee");
    const billing = await departmentName("billing");
    await user.clear(billing);
    await user.type(billing, "support");
    await user.tab();
    expect(john).toHaveDisplayValue("Billing");
    expect(sam).toHaveDisplayValue("Support");

    await user.clear(billing);
    await user.type(billing, "accounts");
    await user.tab();
    expect(john).toHaveDisplayValue("Accounts");
    expect(sam).toHaveDisplayValue("Support");

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: "accounts" }, SAM]);
  });

  it("asks before removing a department people are in, and leaves them without one", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings();

    const select = await departmentOf("John Smith");
    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    let dialog = await screen.findByRole("alertdialog", { name: "Remove billing?" });
    expect(dialog).toHaveTextContent("Callers asking for billing will go to the fallback extension.");
    expect(dialog).toHaveTextContent("1 person in billing will have no department.");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("textbox", { name: "Department name" })).toHaveLength(2);
    expect(select).toHaveDisplayValue("Billing");

    await user.click(screen.getByRole("button", { name: "Remove billing" }));
    dialog = await screen.findByRole("alertdialog", { name: "Remove billing?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(select).toHaveDisplayValue("None");

    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts[0]?.department_extensions).toEqual({ support: "1002" });
    expect(puts[0]?.staff_directory).toEqual([{ ...JOHN, department: null }]);
  });

  it("asks before removing a new department people were put in", async () => {
    mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN, SAM] }) });
    const { user } = renderSettings();

    const john = await departmentOf("John Smith");
    const sam = await departmentOf("Sam Lee");
    await user.click(screen.getByRole("button", { name: "Add department" }));
    await user.type(screen.getAllByRole("textbox", { name: "Department name" })[2]!, "sales");
    await user.type(screen.getAllByRole("textbox", { name: "Extension" })[2]!, "1003");
    await user.selectOptions(john, "Sales");
    await user.selectOptions(sam, "Sales");

    await user.click(screen.getByRole("button", { name: "Remove sales" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove sales?" });
    expect(dialog).toHaveTextContent("2 people in sales will have no department.");
    expect(dialog).not.toHaveTextContent("fallback extension");
  });

  it("marks a duplicate name on the later row", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ staff_directory: [JOHN] }) });
    const { user } = renderSettings();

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
    const { user } = renderSettings();

    const select = await departmentOf("John Smith");
    expect(select).toHaveDisplayValue("Sales");
    await user.type(await screen.findByLabelText("Fallback extension"), "1");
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
    renderSettings();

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
  const group = (row: HTMLElement, name: "Transfer" | "Send notes") =>
    within(row).getByRole("radiogroup", { name: new RegExp(`^${name} for `) });
  const choices = (row: HTMLElement, name: "Transfer" | "Send notes") =>
    within(group(row, name))
      .getAllByRole("radio")
      .map((radio) => radio.closest("label")?.textContent);
  const chosen = (row: HTMLElement, name: "Transfer" | "Send notes") =>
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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
      billing: { transfer: "warm", notes_email: "accounts@acme.test", send_notes: "always" },
      support: { transfer: "warm", notes_email: "help@acme.test", send_notes: "never" },
    });
  });

  it('"Ask the colleague" is not offered on a cold row', async () => {
    const { puts } = mockTenantApi({
      tenant: makeTenant({
        department_options: { support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always" } },
      }),
    });
    const { user } = renderSettings();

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
      billing: { transfer: "cold", notes_email: "billing@acme.test", send_notes: "never" },
      support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always" },
    });
  });

  it("Send notes is Never and disabled without an email, and becomes Ask the colleague when an email is typed on a warm row", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
      billing: { transfer: "warm", notes_email: "billing@acme.test", send_notes: "ask" },
      support: { transfer: "cold", notes_email: "support@acme.test", send_notes: "always" },
    });
  });

  it("refuses a notes email that isn't an address", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
      accounts: { transfer: "cold", notes_email: "billing@acme.test", send_notes: "always" },
    });
  });

  it("sends no options for departments left as they were", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    await user.type(await screen.findByLabelText("Fallback extension"), "1");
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
    const { user } = renderSettings();

    const target = await findRow(row);
    await user.type(await screen.findByLabelText("Fallback extension"), "1");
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
    const { user } = renderSettings();

    const support = await findRow("support");
    await user.type(notesEmail(support), "s@acme.test");
    await user.click(saveButton());

    await waitFor(() => expect(notesEmail(support)).toHaveAccessibleDescription("value is not a valid email address"));
    expect(notesEmail(support)).toHaveFocus();
  });

  it("explains Cold and Warm in the help line", async () => {
    mockTenantApi();
    renderSettings();

    const section = await screen.findByRole("region", { name: "Departments" });
    expect(within(section).getByText(HELP)).toBeInTheDocument();
    const billing = await findRow("billing");
    expect(group(billing, "Transfer")).toHaveAccessibleDescription(HELP);
  });

  it("names the organisation's receptionist in the help line, as typed, or says the receptionist", async () => {
    mockTenantApi({ tenant: makeTenant({ receptionist_name: "Noor" }) });
    renderSettings();
    const section = await screen.findByRole("region", { name: "Departments" });
    expect(within(section).getByText(helpFor("Noor"))).toBeInTheDocument();
    const name = screen.getByLabelText("Receptionist name");
    fireEvent.change(name, { target: { value: "Layla" } });
    expect(within(section).getByText(helpFor("Layla"))).toBeInTheDocument();
    fireEvent.change(name, { target: { value: "" } });
    expect(within(section).getByText(helpFor("the receptionist"))).toBeInTheDocument();
  });

  it("says the receptionist in the help line when the organisation has no name for it", async () => {
    mockTenantApi({ tenant: makeTenant({ receptionist_name: null }) });
    renderSettings();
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
  it("shows all 5 voice options with the current voice selected", async () => {
    mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    renderSettings();

    const aoedeRadio = await screen.findByRole("radio", { name: /Aoede/i });
    expect(aoedeRadio).toBeInTheDocument();
    expect(aoedeRadio).toHaveAttribute("aria-checked", "true");

    const charonRadio = screen.getByRole("radio", { name: /Charon/i });
    expect(charonRadio).toBeInTheDocument();
    expect(charonRadio).toHaveAttribute("aria-checked", "false");
  });

  it("offers ten voices and saves one of the newer ones", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    const { user } = renderSettings();

    await screen.findByRole("radio", { name: /Aoede/i });
    expect(screen.getAllByRole("radio", { name: /Aoede|Kore|Leda|Sulafat|Despina|Charon|Fenrir|Puck|Achird|Algieba/ }))
      .toHaveLength(10);
    await user.click(screen.getByRole("radio", { name: /Sulafat/i }));
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]?.ai_voice).toBe("Sulafat");
  });

  it("selects a new voice and includes it in the saved payload", async () => {
    const { puts } = mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    const { user } = renderSettings();

    const charonRadio = await screen.findByRole("radio", { name: /Charon/i });
    await user.click(charonRadio);
    expect(charonRadio).toHaveAttribute("aria-checked", "true");

    await user.click(saveButton());
    expect(await screen.findByText(SAVED)).toBeInTheDocument();
    expect(puts).toHaveLength(1);
    expect(puts[0]?.ai_voice).toBe("Charon");
  });

  it("toggles voice sample preview on button click", async () => {
    mockTenantApi({ tenant: makeTenant({ ai_voice: "Aoede" }) });
    const { user } = renderSettings();

    const previewBtn = await screen.findByRole("button", { name: "Listen to Aoede" });
    expect(previewBtn).toBeInTheDocument();

    await user.click(previewBtn);
    expect(await screen.findByRole("button", { name: "Stop preview for Aoede" })).toBeInTheDocument();

    const stopBtn = screen.getByRole("button", { name: "Stop preview for Aoede" });
    await user.click(stopBtn);
    expect(await screen.findByRole("button", { name: "Listen to Aoede" })).toBeInTheDocument();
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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

  it("Listen plays the preview", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const bodies: unknown[] = [];
    mockTenantApi({
      preview: (body) => {
        bodies.push(body);
        return wav();
      },
    });
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    const notice = await screen.findByLabelText("AI notice");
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
    const { user } = renderSettings();

    expect(await screen.findByText("Set a receptionist name to use this wording.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Receptionist name"), "Sarah");
    expect(screen.queryByText("Set a receptionist name to use this wording.")).not.toBeInTheDocument();
  });

  it("says why a saved wording isn't used, and when the recording isn't ready", async () => {
    mockTenantApi({
      tenant: makeTenant({ ai_notice_template: "Acme's AI line. Calls are recorded." }),
      notice: { enabled: true, text: DEFAULT_HEARD, is_default: false, audio_ready: false,
               problem: "The notice can be up to 240 characters." },
    });
    renderSettings();

    expect(await screen.findByText(/^Your wording isn't in use/)).toHaveTextContent(
      "Your wording isn't in use: The notice can be up to 240 characters. Callers hear the standard wording until you change it.",
    );
    expect(screen.getByText(/^Not recorded yet/)).toBeInTheDocument();
  });
});

describe("SettingsPage: transcript in summary emails", () => {
  it("transcript checkbox off by default and saves", async () => {
    const { puts } = mockTenantApi();
    const { user } = renderSettings();

    const section = await screen.findByRole("region", { name: "Email notifications" });
    expect(within(section).getByText(/^When a call ends/)).not.toHaveTextContent(/transcript/i);
    const include = within(section).getByRole("checkbox", { name: "Include the transcript in summary emails" });
    expect(include).not.toBeChecked();
    await user.click(include);
    await user.click(saveButton());

    await screen.findByText(SAVED);
    expect(puts[0]).toMatchObject({ email_include_transcript: true });
  });
});

describe("SettingsPage: phone system wiring", () => {
  it("wiring fields shown to super admin only", async () => {
    mockTenantApi();
    const { unmount } = renderSettings();
    await screen.findByLabelText("PBX host / IP");
    expect(screen.queryByLabelText("Trunk name")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Route name")).not.toBeInTheDocument();
    unmount();

    mockTenantApi();
    renderSettings({ me: makeMe("super_admin") });
    expect(await screen.findByLabelText("Trunk name")).toHaveValue("acme-pbx");
    expect(screen.getByLabelText("Route name")).toHaveValue("from-acme");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();
    // Already wired: nothing to suggest.
    expect(screen.queryByRole("button", { name: "Use suggested names" })).not.toBeInTheDocument();
  });

  const unwired = () => makeTenant({ asterisk_trunk: null, asterisk_context: null });

  it("saving another setting on an unwired organisation sends no wiring", async () => {
    const { puts } = mockTenantApi({ tenant: unwired() });
    const { user } = renderSettings({ me: makeMe("super_admin") });

    // Empty, with the subdomain's names only as suggestions: a guessed name would start line monitoring.
    const trunk = await screen.findByLabelText("Trunk name");
    const route = screen.getByLabelText("Route name");
    expect(trunk).toHaveValue("");
    expect(route).toHaveValue("");
    expect(trunk).toHaveAttribute("placeholder", "acme-pbx");
    expect(route).toHaveAttribute("placeholder", "from-acme");
    expect(screen.queryByText("You have unsaved changes")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Receptionist name"), "Sarah");
    await user.click(saveButton());
    await screen.findByText(SAVED);
    expect(puts).toHaveLength(1);
    expect(puts[0]).toMatchObject({ receptionist_name: "Sarah" });
    expect(puts[0]).not.toHaveProperty("asterisk_trunk");
    expect(puts[0]).not.toHaveProperty("asterisk_context");
  });

  it("the suggestion button fills both fields, as unsaved changes", async () => {
    const { puts } = mockTenantApi({ tenant: unwired() });
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings({ me: makeMe("super_admin") });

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const staff = await screen.findByRole("region", { name: "Staff" });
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
    renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
    const { user } = renderSettings();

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
