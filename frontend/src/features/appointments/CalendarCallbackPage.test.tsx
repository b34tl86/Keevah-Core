import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { StrictMode } from "react";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { CalendarCallbackPage } from "./CalendarCallbackPage";
import { makeCalendar } from "./test-utils";

function mockFinish(answer: () => Response = () => HttpResponse.json({ tenant_id: 9, calendar: makeCalendar({ label: "Front desk" }) })) {
  const bodies: unknown[] = [];
  server.use(
    http.post("/api/calendars/oauth/finish", async ({ request }) => {
      bodies.push(await request.json());
      return answer();
    }),
  );
  return bodies;
}

function renderCallback(path: string, me: Me = makeMe("admin")) {
  return renderRoutes(
    [
      {
        path: "/calendar/callback",
        element: (
          <StrictMode>
            <CalendarCallbackPage />
          </StrictMode>
        ),
      },
      { path: "/settings/appointments", element: <p>Appointment settings</p> },
    ],
    { path, me },
  );
}

describe("CalendarCallbackPage", () => {
  it("finishes once, takes the code out of the address, says so and goes back to the settings", async () => {
    const bodies = mockFinish();
    const { router } = renderCallback("/calendar/callback?state=st4te&code=c0de&scope=calendar");

    expect(await screen.findByText("Calendar connected: Front desk")).toBeInTheDocument();
    expect(bodies).toEqual([{ state: "st4te", code: "c0de", error: null }]);
    expect(router.state.location.search).toBe("");
    expect(screen.getByRole("link", { name: "Back to appointment settings" })).toHaveAttribute("href", "/settings/appointments");

    // A moment to read it, then on.
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/appointments"), { timeout: 4000 });
    expect(await screen.findByText("Appointment settings")).toBeInTheDocument();
  });

  it("takes a super admin back to the organisation the calendar is for", async () => {
    mockFinish();
    renderCallback("/calendar/callback?state=st4te&code=c0de", makeMe("super_admin"));
    await screen.findByText("Calendar connected: Front desk");
    expect(screen.getByRole("link", { name: "Back to appointment settings" })).toHaveAttribute(
      "href",
      "/settings/appointments?tenant_id=9",
    );
  });

  it("passes on a refusal from Google or Microsoft and shows the server's reason", async () => {
    const bodies = mockFinish(() => HttpResponse.json({ detail: "You didn't allow access to the calendar." }, { status: 400 }));
    const { router } = renderCallback("/calendar/callback?state=st4te&error=access_denied");

    expect(await screen.findByText("You didn't allow access to the calendar.")).toBeInTheDocument();
    expect(screen.getByText("The calendar wasn't connected")).toBeInTheDocument();
    expect(bodies).toEqual([{ state: "st4te", code: null, error: "access_denied" }]);
    expect(router.state.location.search).toBe("");
    expect(screen.getByRole("link", { name: "Back to appointment settings" })).toBeInTheDocument();
  });

  it("does nothing without a state", async () => {
    const bodies = mockFinish();
    renderCallback("/calendar/callback");
    expect(await screen.findByText("Nothing to finish here")).toBeInTheDocument();
    expect(bodies).toEqual([]);
  });
});
