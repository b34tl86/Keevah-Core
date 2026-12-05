import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { useForm } from "react-hook-form";
import { server } from "@/test/msw";
import { makeTenant, renderPage } from "@/test/render";
import type { ReturnCallStatus, Tenant } from "@/types/api";
import { ReturnCallsSection } from "./ReturnCallsSection";
import { valuesFrom, type SettingsValues } from "./settings-form";

const status = (overrides: Partial<ReturnCallStatus> = {}): ReturnCallStatus => ({
  enabled: true,
  state: "connected",
  detail: null,
  last_event_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  events_24h: 3,
  no_records_warning: null,
  ...overrides,
});

function Harness({ tenant }: { tenant: Tenant }) {
  const form = useForm<SettingsValues>({ defaultValues: valuesFrom(tenant) });
  return <ReturnCallsSection form={form} tenant={tenant} />;
}

const on = makeTenant({ return_calls_enabled: true, return_calls_window_hours: 48 });

describe("ReturnCallsSection", () => {
  it("shows the setup text and the stopped state with Reconnect", async () => {
    let posts = 0;
    server.use(
      http.get("/api/tenants/:id/return-calls", () => HttpResponse.json(status({ state: "stopped", detail: "SIGN_IN_REFUSED" }))),
      http.post("/api/tenants/:id/return-calls/reconnect", () => {
        posts += 1;
        return HttpResponse.json(status({ state: "connecting", detail: null }));
      }),
    );
    const { user } = renderPage(<Harness tenant={on} />);

    expect(
      screen.getByText("On your Yeastar S-Series, the manager user Keevah uses needs read access to call records"),
    ).toBeVisible();
    expect(await screen.findByText("SIGN_IN_REFUSED")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Reconnect" }));
    expect(await screen.findByText("Connecting…")).toBeVisible();
    expect(posts).toBe(1);
    expect(screen.queryByRole("button", { name: "Reconnect" })).not.toBeInTheDocument();
    // The button went away: focus moves to the status line, not the page.
    await waitFor(() => expect(screen.getByText("Connecting…")).toHaveFocus());
  });

  it("keeps focus where it is when Reconnect fails, and doesn't grab it later", async () => {
    let current = status({ state: "stopped", detail: "SIGN_IN_REFUSED" });
    server.use(
      http.get("/api/tenants/:id/return-calls", () => HttpResponse.json(current)),
      http.post("/api/tenants/:id/return-calls/reconnect", () => new HttpResponse(null, { status: 500 })),
    );
    const { user, queryClient } = renderPage(<Harness tenant={on} />);
    await user.click(await screen.findByRole("button", { name: "Reconnect" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't reconnect");
    // The state moves on by itself later (the status refetches): focus stays on the button's old place, not the line.
    current = status({ state: "connecting", detail: null });
    await queryClient.invalidateQueries();
    expect(await screen.findByText("Connecting…")).not.toHaveFocus();
  });

  it("shows when the last record came in once connected", async () => {
    server.use(http.get("/api/tenants/:id/return-calls", () => HttpResponse.json(status())));
    renderPage(<Harness tenant={on} />);
    expect(await screen.findByText("Connected · last record 5 minutes ago")).toBeVisible();
  });

  it("shows the no-records warning", async () => {
    server.use(
      http.get("/api/tenants/:id/return-calls", () =>
        HttpResponse.json(status({ no_records_warning: "No call records have arrived in 24 hours." })),
      ),
    );
    renderPage(<Harness tenant={on} />);
    expect(await screen.findByText("No call records have arrived in 24 hours.")).toBeVisible();
  });

  it("asks nothing while the setting is off", () => {
    let asked = false;
    server.use(http.get("/api/tenants/:id/return-calls", () => ((asked = true), HttpResponse.json(status()))));
    renderPage(<Harness tenant={makeTenant()} />);
    expect(screen.getByRole("checkbox", { name: /Put callers returning a missed call through/ })).not.toBeChecked();
    expect(asked).toBe(false);
  });
});
