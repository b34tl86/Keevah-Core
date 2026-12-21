import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { renderPage } from "@/test/render";
import type { Delivery } from "./api";
import { DeliveryHistory } from "./DeliveryHistory";

const serve = (items: Delivery[]) =>
  server.use(http.get("/api/call-logs/7/deliveries", () => HttpResponse.json({ items })));

describe("DeliveryHistory", () => {
  it("names each recipient with how it went, and says when an address has changed", async () => {
    serve([
      { at: "2026-10-23T10:00:00", kind: "transfer_notes", result: "sent", intended: { type: "department", name: "sales" },
        by: null, to: "sales@acme.example", changed: false },
      { at: "2026-10-23T10:05:00", kind: "share", result: "failed", intended: { type: "member", id: 3, name: "Sara Ali" },
        by: "boss@acme.example", to: "sara@acme.example", reason: "Mailbox unavailable: 550", changed: false },
      { at: "2026-10-23T10:10:00", kind: "summary", result: "not_sent", intended: { type: "org" },
        by: null, to: "old@acme.example", reason: "No email server", changed: true },
    ]);
    renderPage(<DeliveryHistory callId={7} />);

    expect(await screen.findByRole("heading", { name: "Emails about this call" })).toBeVisible();
    const rows = (await screen.findAllByRole("listitem")) as [HTMLElement, HTMLElement, HTMLElement];
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("Sales department")).toBeVisible();
    expect(within(rows[0]).getByText("Sent")).toBeVisible();
    expect(within(rows[1]).getByText("Sara Ali")).toBeVisible();
    expect(within(rows[1]).getByText("Failed")).toBeVisible();
    expect(within(rows[1]).getByText("Mailbox unavailable: 550")).toBeVisible();
    expect(within(rows[1]).getByText(/by boss@acme.example/)).toBeVisible();
    expect(within(rows[1]).getByText("sara@acme.example")).toBeVisible();
    expect(within(rows[2]).getByText("Your organisation's summary address")).toBeVisible();
    expect(within(rows[2]).getByText("Not sent")).toBeVisible();
    expect(within(rows[2]).getByText("This address has changed since")).toBeVisible();
    expect(screen.getAllByText("This address has changed since")).toHaveLength(1);
    expect(rows[0].querySelector("time")).not.toBeNull();
  });

  it("shows no address or reason to someone who isn't sent them", async () => {
    serve([{ at: "2026-10-23T10:00:00", kind: "share", result: "sent", intended: { type: "staff", name: "Omar" }, by: null, changed: false }]);
    renderPage(<DeliveryHistory callId={7} />);
    expect(await screen.findByText("Omar")).toBeVisible();
    expect(screen.queryByText(/@/)).not.toBeInTheDocument();
  });

  it("says so when nothing was emailed", async () => {
    serve([]);
    renderPage(<DeliveryHistory callId={7} />);
    expect(await screen.findByText("No emails about this call yet.")).toBeVisible();
  });
});
