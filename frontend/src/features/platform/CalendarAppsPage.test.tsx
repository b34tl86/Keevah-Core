import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import type { CalendarAppsUpdate } from "@/features/appointments/api";
import { makeCalendarApps, mockAppointmentApi } from "@/features/appointments/test-utils";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { CalendarAppsPage } from "./CalendarAppsPage";

const superMe = makeMe("super_admin");

function mockSave() {
  const sent: CalendarAppsUpdate[] = [];
  server.use(
    http.put("/api/system/calendar-apps", async ({ request }) => {
      const body = (await request.json()) as CalendarAppsUpdate;
      sent.push(body);
      const apps = makeCalendarApps();
      if (body.google) apps.google = { client_id: body.google.client_id || null, has_secret: !!body.google.client_id };
      if (body.microsoft) {
        apps.microsoft = {
          client_id: body.microsoft.client_id || null,
          has_secret: !!body.microsoft.client_id,
          tenant: body.microsoft.tenant ?? "common",
        };
      }
      return HttpResponse.json(apps);
    }),
  );
  return sent;
}

async function renderCalendarApps() {
  const utils = renderPage(<CalendarAppsPage />, { path: "/settings/calendar-apps", me: superMe });
  await screen.findByRole("form", { name: "Google Calendar" });
  return utils;
}

describe("CalendarAppsPage", () => {
  it("shows the redirect URI to copy, and which services are set up, never a secret", async () => {
    mockAppointmentApi();
    const { user } = await renderCalendarApps();

    expect(screen.getByRole("textbox", { name: "Redirect URI" })).toHaveValue("https://keevah.acme.test/calendar/callback");
    const google = screen.getByRole("form", { name: "Google Calendar" });
    expect(within(google).getByText("Set up: organisations can connect calendars.")).toBeInTheDocument();
    expect(within(google).getByLabelText("Client ID")).toHaveValue("123.apps.googleusercontent.com");
    expect(within(google).getByLabelText("Client secret")).toHaveValue("");
    expect(within(google).getByLabelText("Client secret")).toHaveAttribute("placeholder", "Saved");
    expect(within(google).getByText("Saved. Leave it blank to keep it.")).toBeInTheDocument();
    await user.click(within(google).getByRole("button", { name: "More about Google Calendar" }));
    expect(screen.getByText(/Enable the Google Calendar API/)).toBeInTheDocument();

    const microsoft = screen.getByRole("form", { name: "Microsoft 365 (Outlook)" });
    expect(within(microsoft).getByText("Not set up yet.")).toBeInTheDocument();
    // Not set up: its steps are on the page, not behind a "?".
    expect(within(microsoft).getByText(/open App registrations/)).toBeVisible();
    expect(within(microsoft).queryByRole("button", { name: "More about Microsoft 365 (Outlook)" })).not.toBeInTheDocument();
    expect(within(microsoft).getByLabelText("Directory (tenant) ID")).toHaveValue("common");
    expect(within(microsoft).queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("sets up Microsoft 365, and asks for the secret the first time", async () => {
    mockAppointmentApi();
    const sent = mockSave();
    const { user } = await renderCalendarApps();
    const microsoft = screen.getByRole("form", { name: "Microsoft 365 (Outlook)" });

    await user.type(within(microsoft).getByLabelText("Application (client) ID"), "0000-app");
    await user.click(within(microsoft).getByRole("button", { name: "Save" }));
    expect(await within(microsoft).findByText("Enter the client secret.")).toBeInTheDocument();
    expect(sent).toEqual([]);

    await user.type(within(microsoft).getByLabelText("Client secret"), "s3cret");
    await user.clear(within(microsoft).getByLabelText("Directory (tenant) ID"));
    await user.type(within(microsoft).getByLabelText("Directory (tenant) ID"), "acme.onmicrosoft.com");
    await user.click(within(microsoft).getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(sent).toEqual([
        { microsoft: { client_id: "0000-app", client_secret: "s3cret", tenant: "acme.onmicrosoft.com" } },
      ]),
    );
    expect(await within(microsoft).findByText("Set up: organisations can connect calendars.")).toBeInTheDocument();
  });

  it("keeps the saved secret when it's left blank", async () => {
    mockAppointmentApi();
    const sent = mockSave();
    const { user } = await renderCalendarApps();
    const google = screen.getByRole("form", { name: "Google Calendar" });

    await user.clear(within(google).getByLabelText("Client ID"));
    await user.type(within(google).getByLabelText("Client ID"), "456.apps.googleusercontent.com");
    await user.click(within(google).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(sent).toEqual([{ google: { client_id: "456.apps.googleusercontent.com", client_secret: null } }]));
  });

  it("asks before removing a service", async () => {
    mockAppointmentApi();
    const sent = mockSave();
    const { user } = await renderCalendarApps();
    const google = screen.getByRole("form", { name: "Google Calendar" });

    await user.click(within(google).getByRole("button", { name: "Remove" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove Google Calendar?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(sent).toEqual([{ google: { client_id: "" } }]));
    expect(await within(google).findByText("Not set up yet.")).toBeInTheDocument();
  });

  it("shows a reason the server gives under its field", async () => {
    mockAppointmentApi();
    server.use(
      http.put("/api/system/calendar-apps", () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "google", "client_id"], msg: "That isn't a Google client ID.", type: "value_error" }] },
          { status: 422 },
        ),
      ),
    );
    const { user } = await renderCalendarApps();
    const google = screen.getByRole("form", { name: "Google Calendar" });

    await user.type(within(google).getByLabelText("Client ID"), "x");
    await user.click(within(google).getByRole("button", { name: "Save" }));
    expect(await within(google).findByText("That isn't a Google client ID.")).toBeInTheDocument();
  });

  it("saves whether new organisations get Appointments", async () => {
    mockAppointmentApi();
    const sent: unknown[] = [];
    server.use(
      http.put("/api/system/platform-defaults", async ({ request }) => {
        const body = (await request.json()) as { appointments_enabled: boolean };
        sent.push(body);
        return HttpResponse.json(body);
      }),
    );
    const { user } = await renderCalendarApps();

    const box = await screen.findByRole("checkbox", { name: "New organisations get Appointments" });
    expect(box).toBeChecked();
    await user.click(box);
    expect(await screen.findByText("New organisations won't get Appointments")).toBeInTheDocument();
    expect(sent).toEqual([{ appointments_enabled: false }]);
    expect(box).not.toBeChecked();
  });

  it("points to where an organisation's own setting lives", async () => {
    mockAppointmentApi();
    await renderCalendarApps();
    expect(await screen.findByText(/under Settings → Phone system → Organisation\./)).toBeInTheDocument();
  });

  it("keeps focus on the checkbox while it saves, and ignores clicks until it's done", async () => {
    mockAppointmentApi();
    const sent: unknown[] = [];
    let release = () => {};
    const held = new Promise<void>((resolve) => { release = resolve; });
    server.use(
      http.put("/api/system/platform-defaults", async ({ request }) => {
        const body = (await request.json()) as { appointments_enabled: boolean };
        sent.push(body);
        await held;
        return HttpResponse.json(body);
      }),
    );
    const { user } = await renderCalendarApps();

    const box = await screen.findByRole("checkbox", { name: "New organisations get Appointments" });
    await user.click(box);
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(box).toHaveFocus();
    expect(box).not.toBeDisabled();
    expect(box).toHaveAttribute("aria-disabled", "true");
    await user.click(box);
    expect(sent).toHaveLength(1);
    release();
    expect(await screen.findByText("New organisations won't get Appointments")).toBeInTheDocument();
    expect(box).toHaveFocus();
    expect(box).not.toHaveAttribute("aria-disabled", "true");
  });
});

