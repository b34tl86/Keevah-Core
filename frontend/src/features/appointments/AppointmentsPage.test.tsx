import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { routes as appRoutes } from "@/router";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderPage, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import type { Appointment } from "./api";
import { AppointmentsPage } from "./AppointmentsPage";
import { formatWhen } from "./format";
import { makeAppointment } from "./test-utils";

function mockList(items: Appointment[] = [makeAppointment()], total = items.length) {
  const requests: URLSearchParams[] = [];
  server.use(
    http.get("/api/appointments", ({ request }) => {
      const params = new URL(request.url).searchParams;
      requests.push(params);
      return HttpResponse.json({ items, total, page: Number(params.get("page")), page_size: 25 });
    }),
  );
  return requests;
}

const renderList = (path = "/appointments", me: Me = makeMe("staff")) => renderPage(<AppointmentsPage />, { path, me });

describe("AppointmentsPage", () => {
  it("lists upcoming appointments in their own time zone, with a link to the call", async () => {
    const requests = mockList([
      makeAppointment(),
      makeAppointment({ id: 12, status: "cancelled", caller_name: null, caller_number: null, call_id: null, type_name: "Site visit" }),
    ]);
    renderList();

    const table = await screen.findByRole("table", { name: "Appointments" });
    const [, first, second] = within(table).getAllByRole("row");
    // 06:30 UTC is 10:30 in Dubai.
    expect(first).toHaveTextContent(/Wed 18 Nov( 2026)?, 10:30/);
    expect(first).toHaveTextContent("Consultation");
    expect(first).toHaveTextContent("Alice Wong");
    expect(first).toHaveTextContent("Booked");
    expect(within(first!).getByRole("link", { name: "View call" })).toHaveAttribute("href", "/call-logs/101");
    expect(second).toHaveTextContent("Unknown caller");
    expect(second).toHaveTextContent("Cancelled");
    expect(within(second!).queryByRole("link")).not.toBeInTheDocument();

    expect(requests[0]!.get("when")).toBe("upcoming");
    expect(requests[0]!.get("page")).toBe("1");
    expect(screen.getByRole("button", { name: "Upcoming" })).toHaveAttribute("aria-pressed", "true");
  });

  it("switches to past or all appointments, and pages through them", async () => {
    const requests = mockList([makeAppointment()], 60);
    const { user, router } = renderList();
    await screen.findByRole("table", { name: "Appointments" });

    await user.click(screen.getByRole("button", { name: "Past" }));
    await waitFor(() => expect(requests.at(-1)!.get("when")).toBe("past"));
    expect(router.state.location.search).toBe("?when=past");

    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(requests.at(-1)!.get("page")).toBe("2"));
    expect(router.state.location.search).toBe("?when=past&page=2");

    await user.click(screen.getByRole("button", { name: "All" }));
    await waitFor(() => expect(requests.at(-1)!.get("when")).toBe("all"));
    expect(requests.at(-1)!.get("page")).toBe("1");
  });

  it("says when there are none", async () => {
    mockList([]);
    renderList();
    expect(await screen.findByText("No upcoming appointments")).toBeInTheDocument();
  });

  it("asks for one organisation's appointments as a super admin, starting on the first", async () => {
    const requests = mockList();
    server.use(
      http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 9, name: "Globex" }), makeTenant({ id: 7, name: "Acme Corp" })])),
    );
    const { user, router } = renderList("/appointments", makeMe("super_admin"));

    await screen.findByRole("table", { name: "Appointments" });
    expect(router.state.location.search).toBe("?tenant_id=9");
    expect(requests.at(-1)!.get("tenant_id")).toBe("9");

    await user.selectOptions(screen.getByLabelText("Organisation"), "7");
    await waitFor(() => expect(requests.at(-1)!.get("tenant_id")).toBe("7"));
  });
});

describe("formatWhen", () => {
  it("shows the year only when it isn't this year's", () => {
    const now = new Date("2026-11-12T08:00:00Z");
    expect(formatWhen("2026-11-18T06:30:00", "Asia/Dubai", now)).toBe("Wed 18 Nov, 10:30");
    expect(formatWhen("2027-01-04T05:00:00", "Asia/Dubai", now)).toBe("Mon 4 Jan 2027, 09:00");
    expect(formatWhen(null, "Asia/Dubai", now)).toBe("—");
  });

  it("is closed to someone without View appointments, and opens for someone given it", async () => {
    mockList();
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    const closed = renderRoutes(appRoutes, { me: makeMe("manager"), path: "/appointments" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    closed.unmount();
    renderRoutes(appRoutes, { me: withCaps(makeMe("manager"), { add: ["appointments.view"] }), path: "/appointments" });
    expect(await screen.findByRole("table", { name: "Appointments" })).toBeInTheDocument();
  });
});
