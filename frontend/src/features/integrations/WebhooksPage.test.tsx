import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { afterEach, describe, expect, it } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { Webhook, WebhookDelivery, WebhookInput } from "./api";
import { WebhooksPage } from "./WebhooksPage";

afterEach(() => {
  toast.dismiss();
});

function makeHook(overrides: Partial<Webhook> = {}): Webhook {
  return {
    id: 1,
    url: "https://crm.example.com/hooks/keevah",
    description: "CRM",
    events: ["call.ended", "message.taken"],
    include_transcript: false,
    is_active: true,
    disabled_reason: null,
    consecutive_failures: 0,
    last_success_at: "2026-11-10T09:00:00",
    last_failure_at: null,
    created_at: "2026-11-01T09:00:00",
    created_by: "Ada Admin",
    ...overrides,
  };
}

function makeDelivery(overrides: Partial<WebhookDelivery> = {}): WebhookDelivery {
  return {
    id: 11,
    event: "call.ended",
    event_id: "evt_1",
    status: "failed",
    attempts: 10,
    next_attempt_at: null,
    last_status_code: 500,
    last_error: "The receiver answered 500",
    last_duration_ms: 120,
    history: [],
    created_at: "2026-11-10T09:00:00",
    delivered_at: null,
    ...overrides,
  };
}

function mockWebhooks({ hooks = [makeHook()], create }: { hooks?: Webhook[]; create?: (b: WebhookInput) => Response } = {}) {
  const base = "/api/tenants/7/webhooks";
  const sent = { created: [] as WebhookInput[], patched: [] as unknown[], resent: [] as string[], tested: [] as string[] };
  server.use(
    http.get(base, () => HttpResponse.json(hooks)),
    http.post(base, async ({ request }) => {
      const body = (await request.json()) as WebhookInput;
      sent.created.push(body);
      if (create) return create(body);
      return HttpResponse.json({ ...makeHook({ id: 2, ...body }), secret: "whsec_shown_once_secret" }, { status: 201 });
    }),
    http.patch(`${base}/:id`, async ({ request }) => {
      sent.patched.push(await request.json());
      return HttpResponse.json(makeHook());
    }),
    http.get(`${base}/:id/deliveries`, () => HttpResponse.json([makeDelivery()])),
    http.post(`${base}/:id/deliveries/:delivery/resend`, ({ params }) => {
      sent.resent.push(String(params.delivery));
      return HttpResponse.json(makeDelivery({ id: 12, status: "pending", attempts: 0 }), { status: 202 });
    }),
    http.post(`${base}/:id/test`, ({ params }) => {
      sent.tested.push(String(params.id));
      return HttpResponse.json(makeDelivery({ id: 13, event: "webhook.test", status: "pending", attempts: 0 }), {
        status: 202,
      });
    }),
  );
  return sent;
}

describe("WebhooksPage", () => {
  it("lists each webhook with what it sends and how it's doing", async () => {
    mockWebhooks({
      hooks: [
        makeHook(),
        makeHook({ id: 3, description: "", url: "https://hooks.zapier.com/x", is_active: false, disabled_reason: "Its receiver failed every request for more than a day" }),
      ],
    });
    renderPage(<WebhooksPage />, { path: "/settings/webhooks", me: makeMe("admin") });
    expect(await screen.findByRole("heading", { level: 2, name: "CRM" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Webhooks" })).toBeInTheDocument();
    expect(screen.getAllByText("A call ends, A caller leaves a message")).toHaveLength(2);
    expect(screen.getByRole("heading", { level: 2, name: "hooks.zapier.com" })).toBeInTheDocument();
    expect(screen.getByText(/Keevah switched this off: Its receiver failed/)).toBeInTheDocument();
  });

  it("says when there are none, and adds one, showing its secret once", async () => {
    const sent = mockWebhooks({ hooks: [] });
    const { user } = renderPage(<WebhooksPage />, { path: "/settings/webhooks", me: makeMe("admin") });
    expect(await screen.findByText("No webhooks yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add webhook" }));
    const dialog = await screen.findByRole("dialog", { name: "Add webhook" });
    await user.type(within(dialog).getByLabelText("Address"), "https://crm.example.com/hooks/keevah");
    await user.click(within(dialog).getByLabelText(/A caller leaves a message/));
    await user.click(within(dialog).getByRole("button", { name: "Add webhook" }));

    const shown = await screen.findByRole("dialog", { name: "Copy the signing secret" });
    expect(within(shown).getByText("whsec_shown_once_secret")).toBeInTheDocument();
    expect(sent.created).toEqual([
      { url: "https://crm.example.com/hooks/keevah", description: "", events: ["call.ended", "message.taken"], include_transcript: false },
    ]);
    const done = within(shown).getByRole("button", { name: "Done" });
    expect(done).toBeDisabled();
    await user.click(within(shown).getByLabelText("I've saved it somewhere safe"));
    await user.click(done);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("puts the API's word on an address under the field", async () => {
    mockWebhooks({
      hooks: [],
      create: () => fieldError("url", "Webhooks can't go to this computer or a private network."),
    });
    const { user } = renderPage(<WebhooksPage />, { path: "/settings/webhooks", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Add webhook" }));
    const dialog = await screen.findByRole("dialog", { name: "Add webhook" });
    await user.type(within(dialog).getByLabelText("Address"), "https://10.0.0.5/hook");
    await user.click(within(dialog).getByRole("button", { name: "Add webhook" }));
    expect(await within(dialog).findByText("Webhooks can't go to this computer or a private network.")).toBeInTheDocument();
  });

  it("sends a test, shows the delivery log and resends a failed one", async () => {
    const sent = mockWebhooks();
    const { user } = renderPage(<WebhooksPage />, { path: "/settings/webhooks", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Send test" }));
    await waitFor(() => expect(sent.tested).toEqual(["1"]));
    const log = await screen.findByRole("table", { name: "Delivery log for CRM" });
    expect(within(log).getByText("The receiver answered 500 · 120 ms")).toBeInTheDocument();
    await user.click(within(log).getByRole("button", { name: /Resend A call ends/ }));
    await waitFor(() => expect(sent.resent).toEqual(["11"]));
  });

  it("switches one off from its menu", async () => {
    const sent = mockWebhooks();
    const { user } = renderPage(<WebhooksPage />, { path: "/settings/webhooks", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Actions for CRM" }));
    await user.click(await screen.findByRole("menuitem", { name: "Switch off" }));
    await waitFor(() => expect(sent.patched).toEqual([{ is_active: false }]));
  });

  it("only lets someone who reads transcripts include them", async () => {
    mockWebhooks({ hooks: [] });
    const me = makeMe("admin");
    me.active!.capabilities = me.active!.capabilities.filter((c) => c !== "calls.transcripts");
    const { user } = renderPage(<WebhooksPage />, { path: "/settings/webhooks", me });
    await user.click(await screen.findByRole("button", { name: "Add webhook" }));
    const dialog = await screen.findByRole("dialog", { name: "Add webhook" });
    expect(within(dialog).getByLabelText("Include transcript")).toBeDisabled();
    expect(within(dialog).getByText("Only someone who can read transcripts can turn this on.")).toBeInTheDocument();
  });
});
