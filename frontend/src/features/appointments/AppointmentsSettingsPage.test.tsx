import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import type { Me } from "@/types/api";
import type { AppointmentSettingsUpdate, ConnectCalendar } from "./api";
import { AppointmentsSettingsPage } from "./AppointmentsSettingsPage";
import { leaveFor } from "./redirect";
import { makeAppointmentSettings, makeCalendar, makeCalendars, mockAppointmentApi } from "./test-utils";

vi.mock("./redirect", () => ({ leaveFor: vi.fn() }));

/** The writes, recorded. */
function mockWrites() {
  const sent = { connects: [] as ConnectCalendar[], deleted: [] as string[], saved: [] as AppointmentSettingsUpdate[] };
  server.use(
    http.post("/api/tenants/7/calendars/connect", async ({ request }) => {
      sent.connects.push((await request.json()) as ConnectCalendar);
      return HttpResponse.json({ authorize_url: "https://accounts.google.test/o/oauth2/auth?state=abc" });
    }),
    http.delete("/api/tenants/7/calendars/:id", ({ params }) => {
      sent.deleted.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
    http.put("/api/tenants/7/appointment-settings", async ({ request }) => {
      const body = (await request.json()) as AppointmentSettingsUpdate;
      sent.saved.push(body);
      return HttpResponse.json(makeAppointmentSettings({ ...body, types: body.types.map((t, i) => ({ ...t, id: t.id ?? `n${i}` })) }));
    }),
  );
  return sent;
}

async function renderAppointments({ me = makeMe("admin"), path = "/settings/appointments" }: { me?: Me; path?: string } = {}) {
  const utils = renderPage(<AppointmentsSettingsPage />, { path, me });
  await screen.findByRole("region", { name: "Calendars" });
  return utils;
}

describe("AppointmentsSettingsPage: what's set", () => {
  it("lists the calendars, the appointment types, the bookable hours and the rules", async () => {
    mockAppointmentApi({
      calendars: makeCalendars({
        calendars: [
          makeCalendar(),
          makeCalendar({ id: 4, provider: "microsoft", owner_kind: "department", owner_name: "Sales", label: "Sales team", status: "reconnect" }),
        ],
      }),
    });
    await renderAppointments();

    const calendars = screen.getByRole("list", { name: "Connected calendars" });
    const [desk, sales] = within(calendars).getAllByRole("listitem");
    expect(desk).toHaveTextContent("Front desk");
    expect(desk).toHaveTextContent("Google · desk@acme.test · The organisation");
    expect(desk).toHaveTextContent("Connected");
    expect(sales).toHaveTextContent("Microsoft 365");
    expect(sales).toHaveTextContent("Sales (department)");
    expect(sales).toHaveTextContent("This calendar stopped working");
    expect(within(sales!).getByRole("button", { name: "Reconnect Sales team" })).toBeInTheDocument();
    expect(within(desk!).queryByRole("button", { name: /Reconnect/ })).not.toBeInTheDocument();

    expect(screen.getByRole("checkbox", { name: "Let Keevah book appointments on calls" })).toBeChecked();
    expect(screen.getByLabelText("Name")).toHaveValue("Consultation");
    expect(screen.getByLabelText("Length (minutes)")).toHaveValue("30");
    expect(screen.getByLabelText("Buffer after (minutes)")).toHaveValue("10");
    expect(screen.getByLabelText("Books into")).toHaveValue("3");

    expect(screen.getByText(/Times are in Asia\/Dubai, the organisation's time zone/)).toBeInTheDocument();
    expect(screen.getByLabelText("Monday period 2 from")).toHaveValue("14:00");
    expect(screen.getByLabelText("Tuesday period 1 to")).toHaveValue("17:00");
    expect(screen.queryByLabelText("Wednesday period 1 from")).not.toBeInTheDocument();
    expect(screen.getAllByText("Not bookable")).toHaveLength(5);

    expect(screen.getByLabelText("How far ahead (days)")).toHaveValue("30");
    expect(screen.getByLabelText("Minimum notice")).toHaveValue("120");
    expect(screen.getByLabelText("Start times every")).toHaveValue("30");
  });

  it("says why booking isn't running yet", async () => {
    mockAppointmentApi({
      settings: makeAppointmentSettings({ enabled: false, ready: false, why_not: "Connect a calendar first.", types: [] }),
      calendars: makeCalendars({ calendars: [] }),
    });
    await renderAppointments();

    expect(screen.getByRole("note")).toHaveTextContent("Booking stays off until it's ready. Connect a calendar first.");
    expect(screen.getByText("No calendars connected yet.")).toBeInTheDocument();
    expect(screen.getByText(/No appointment types yet/)).toBeInTheDocument();
  });

  it("sends an admin to ask a super admin when no calendar service is set up; a super admin gets the link", async () => {
    mockAppointmentApi({ calendars: makeCalendars({ providers: { google: false, microsoft: false }, calendars: [] }) });
    await renderAppointments();
    expect(screen.queryByRole("button", { name: "Connect a calendar" })).not.toBeInTheDocument();
    expect(screen.getByText(/A super admin sets them up in/)).toHaveTextContent("Settings → Calendar apps");
    expect(screen.queryByRole("link", { name: "Settings → Calendar apps" })).not.toBeInTheDocument();
  });

  it("links a super admin to Calendar apps, on the organisation in the address", async () => {
    mockAppointmentApi({ calendars: makeCalendars({ providers: { google: false, microsoft: false } }) });
    const requested: string[] = [];
    server.events.on("request:start", ({ request }) => {
      requested.push(new URL(request.url).pathname);
    });
    await renderAppointments({ me: makeMe("super_admin"), path: "/settings/appointments?tenant_id=9" });
    expect(screen.getByRole("link", { name: "Settings → Calendar apps" })).toHaveAttribute("href", "/settings/calendar-apps");
    expect(requested).toContain("/api/tenants/9/calendars");
    server.events.removeAllListeners();
  });

  it("starts a super admin on the first organisation", async () => {
    mockAppointmentApi();
    server.use(http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 9, name: "Globex" })])));
    const { router } = renderPage(<AppointmentsSettingsPage />, { path: "/settings/appointments", me: makeMe("super_admin") });
    await waitFor(() => expect(router.state.location.search).toBe("?tenant_id=9"));
  });
});

describe("AppointmentsSettingsPage: calendars", () => {
  it("connects a department's calendar: asks the server where to sign in, then goes there", async () => {
    mockAppointmentApi();
    const sent = mockWrites();
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("button", { name: "Connect a calendar" }));
    const dialog = await screen.findByRole("dialog", { name: "Connect a calendar" });
    await user.selectOptions(within(dialog).getByLabelText("Calendar service"), "microsoft");
    await user.selectOptions(within(dialog).getByLabelText("Whose calendar"), "department");
    await user.selectOptions(within(dialog).getByLabelText("Department"), "Support");
    await user.click(within(dialog).getByRole("button", { name: "Continue to Microsoft 365" }));

    await waitFor(() => expect(leaveFor).toHaveBeenCalledWith("https://accounts.google.test/o/oauth2/auth?state=abc"));
    expect(sent.connects).toEqual([{ provider: "microsoft", owner_kind: "department", owner_name: "Support" }]);
    // The settings form wasn't saved along with it.
    expect(sent.saved).toEqual([]);
  });

  it("offers only the services the server has set up, and the organisation's own calendar by default", async () => {
    mockAppointmentApi({ calendars: makeCalendars({ providers: { google: true, microsoft: false } }) });
    const sent = mockWrites();
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("button", { name: "Connect a calendar" }));
    const dialog = await screen.findByRole("dialog", { name: "Connect a calendar" });
    expect(within(dialog).queryByLabelText("Calendar service")).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Continue to Google" }));
    await waitFor(() => expect(sent.connects).toEqual([{ provider: "google", owner_kind: "organisation", owner_name: null }]));
  });

  it("can't connect a person's calendar when there's no staff yet", async () => {
    mockAppointmentApi({ calendars: makeCalendars({ owners: { departments: [], people: [] } }) });
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("button", { name: "Connect a calendar" }));
    const dialog = await screen.findByRole("dialog", { name: "Connect a calendar" });
    await user.selectOptions(within(dialog).getByLabelText("Whose calendar"), "person");
    expect(within(dialog).getByText(/No staff yet/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Continue to Google" })).toBeDisabled();
  });

  it("reconnects a calendar that stopped working", async () => {
    mockAppointmentApi({
      calendars: makeCalendars({
        calendars: [makeCalendar({ id: 4, owner_kind: "person", owner_name: "Sara Ali", label: "Sara", status: "reconnect" })],
      }),
    });
    const sent = mockWrites();
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("button", { name: "Reconnect Sara" }));
    await waitFor(() =>
      expect(sent.connects).toEqual([{ provider: "google", owner_kind: "person", owner_name: "Sara Ali", reconnect_id: 4 }]),
    );
    expect(leaveFor).toHaveBeenCalled();
  });

  it("asks before disconnecting a calendar", async () => {
    mockAppointmentApi();
    const sent = mockWrites();
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("button", { name: "Disconnect Front desk" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Disconnect Front desk?" });
    await user.click(within(confirm).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(sent.deleted).toEqual(["3"]));
    expect(sent.saved).toEqual([]);
  });
});

describe("AppointmentsSettingsPage: saving", () => {
  it("saves the switch, the types, the hours and the rules in one go", async () => {
    mockAppointmentApi();
    const sent = mockWrites();
    const { user } = await renderAppointments();

    await user.click(screen.getByRole("checkbox", { name: "Let Keevah book appointments on calls" }));
    await user.click(screen.getByRole("button", { name: "Add appointment type" }));
    const names = screen.getAllByLabelText("Name");
    await user.type(names[1]!, "Site visit");
    const lengths = screen.getAllByLabelText("Length (minutes)");
    await user.clear(lengths[1]!);
    await user.type(lengths[1]!, "90");
    await user.click(screen.getByRole("button", { name: "Add a period on Wednesday" }));
    await user.click(screen.getByRole("button", { name: "Remove Monday period 2" }));
    await user.clear(screen.getByLabelText("How far ahead (days)"));
    await user.type(screen.getByLabelText("How far ahead (days)"), "60");
    await user.selectOptions(screen.getByLabelText("Minimum notice"), "1440");
    await user.selectOptions(screen.getByLabelText("Start times every"), "15");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(sent.saved).toHaveLength(1));
    expect(sent.saved[0]).toEqual({
      enabled: false,
      hours: {
        mon: [["09:00", "13:00"]],
        tue: [["09:00", "17:00"]],
        wed: [["09:00", "17:00"]],
        thu: [],
        fri: [],
        sat: [],
        sun: [],
      },
      days_ahead: 60,
      min_notice_minutes: 1440,
      slot_step_minutes: 15,
      types: [
        { id: "t1", name: "Consultation", minutes: 30, buffer_before: 0, buffer_after: 10, calendar_id: 3 },
        // The only calendar is chosen for a new type.
        { id: null, name: "Site visit", minutes: 90, buffer_before: 0, buffer_after: 0, calendar_id: 3 },
      ],
    });
    expect(await screen.findByText("Appointment settings saved")).toBeInTheDocument();
  });

  it("checks the periods and the numbers before sending", async () => {
    mockAppointmentApi();
    const sent = mockWrites();
    const { user } = await renderAppointments();

    const to = screen.getByLabelText("Tuesday period 1 to");
    await user.clear(to);
    await user.type(to, "08:00");
    await user.clear(screen.getByLabelText("Length (minutes)"));
    await user.type(screen.getByLabelText("Length (minutes)"), "1000");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("On Tuesday, each period must start before it ends.")).toBeInTheDocument();
    expect(screen.getByText("From 5 to 480 minutes.")).toBeInTheDocument();
    expect(sent.saved).toEqual([]);
  });

  it("shows the server's reason under the field it's about", async () => {
    mockAppointmentApi();
    server.use(
      http.put("/api/tenants/7/appointment-settings", () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "types", 0, "calendar_id"], msg: "That calendar isn't connected.", type: "value_error" }] },
          { status: 422 },
        ),
      ),
    );
    const { user } = await renderAppointments();

    await user.clear(screen.getByLabelText("How far ahead (days)"));
    await user.type(screen.getByLabelText("How far ahead (days)"), "10");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("That calendar isn't connected.")).toBeInTheDocument();
    expect(screen.getByLabelText("Books into")).toHaveAttribute("aria-invalid", "true");
  });

  it("shows a reason the server gives for the whole form", async () => {
    mockAppointmentApi();
    server.use(http.put("/api/tenants/7/appointment-settings", () => fieldError("hours", "Too many periods on Monday.", 422)));
    const { user } = await renderAppointments();

    await user.clear(screen.getByLabelText("How far ahead (days)"));
    await user.type(screen.getByLabelText("How far ahead (days)"), "10");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many periods on Monday.");
  });
});
