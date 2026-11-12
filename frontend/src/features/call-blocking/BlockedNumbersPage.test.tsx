import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { describe, expect, it } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import type { BlockEntry, CallBlocking, Me } from "@/types/api";
import type { EntryInput, SettingsInput } from "./api";
import { BlockedNumbersPage, PlatformBlockedNumbersPage } from "./BlockedNumbersPage";

afterEach(() => {
  toast.dismiss();
});

function makeEntry(overrides: Partial<BlockEntry> = {}): BlockEntry {
  return {
    id: 1,
    list: "block",
    kind: "number",
    number: "+44 7700 900123",
    note: "Robocall",
    source: "call",
    created_at: "2026-11-01T09:00:00",
    created_by: "Sam Lee",
    blocked_calls: 4,
    last_blocked_at: "2026-11-05T10:00:00",
    ...overrides,
  };
}

function mockBlocking({ entries = [makeEntry(), makeEntry({ id: 2, list: "allow", number: "+971 50 555 0101", note: null, source: "manual", blocked_calls: 0 })], add }: {
  entries?: BlockEntry[];
  add?: (body: EntryInput) => Response;
} = {}) {
  let list = [...entries];
  const sent = { added: [] as EntryInput[], removed: [] as string[], settings: [] as SettingsInput[] };
  const base = "/api/tenants/7/call-blocking";
  const body = (): CallBlocking => ({
    entries: list,
    settings: { action: "hang_up", message: null, default_message: "Sorry, {organisation} can't take your call. Goodbye.", auto_block: false, has_fallback: true },
    platform_entries: 2,
  });
  server.use(
    http.get(base, () => HttpResponse.json(body())),
    http.post(`${base}/entries`, async ({ request }) => {
      const input = (await request.json()) as EntryInput;
      sent.added.push(input);
      if (add) return add(input);
      const entry = makeEntry({ id: 9, number: input.number, list: input.list, kind: input.kind, note: input.note ?? null, source: "manual", blocked_calls: 0 });
      list = [...list, entry];
      return HttpResponse.json(entry, { status: 201 });
    }),
    http.delete(`${base}/entries/:id`, ({ params }) => {
      sent.removed.push(String(params.id));
      list = list.filter((e) => String(e.id) !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
    http.put(`${base}/settings`, async ({ request }) => {
      const input = (await request.json()) as SettingsInput;
      sent.settings.push(input);
      return HttpResponse.json({ ...body().settings, ...input });
    }),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 7 })])),
  );
  return sent;
}

async function renderBlocked(me: Me = makeMe("admin")) {
  const utils = renderPage(<BlockedNumbersPage />, { path: "/settings/blocked-numbers", me });
  await screen.findByRole("table", { name: "Blocked numbers" });
  return utils;
}

describe("BlockedNumbersPage", () => {
  it("lists blocked and allowed numbers, and the platform's count", async () => {
    mockBlocking();
    await renderBlocked();
    const blocked = screen.getByRole("table", { name: "Blocked numbers" });
    expect(within(blocked).getByText("+44 7700 900123")).toBeInTheDocument();
    expect(within(blocked).getByText("Robocall")).toBeInTheDocument();
    expect(within(blocked).getByText("Blocked from a call by Sam Lee")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Allowed numbers" })).getByText("+971 50 555 0101")).toBeInTheDocument();
    expect(screen.getByText(/The platform also blocks 2 numbers or prefixes/)).toBeInTheDocument();
  });

  it("blocks a number, and puts the server's reason under the field", async () => {
    const sent = mockBlocking({
      add: (body) =>
        body.number === "201"
          ? fieldError("number", "That's a staff extension. Staff are never blocked.", 409)
          : HttpResponse.json(makeEntry({ id: 9, number: body.number }), { status: 201 }),
    });
    const { user } = await renderBlocked();
    const number = screen.getByLabelText("Number");
    await user.type(number, "201");
    await user.click(screen.getByRole("button", { name: "Block" }));
    await waitFor(() => expect(number).toHaveAccessibleDescription("That's a staff extension. Staff are never blocked."));

    await user.clear(number);
    await user.type(number, "+234 801 555 0000");
    await user.click(screen.getByRole("button", { name: "Block" }));
    expect(await screen.findByText("+234 801 555 0000 blocked")).toBeInTheDocument();
    expect(sent.added.at(-1)).toEqual({ number: "+234 801 555 0000", kind: "number", list: "block" });
  });

  it("unblocks after asking", async () => {
    const sent = mockBlocking();
    const { user } = await renderBlocked(makeMe("receptionist"));
    await user.click(screen.getByRole("button", { name: "Unblock +44 7700 900123" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Unblock +44 7700 900123?" });
    await user.click(within(confirm).getByRole("button", { name: "Unblock" }));
    await waitFor(() => expect(sent.removed).toEqual(["1"]));
  });

  it("lets admins choose what blocked callers get; receptionists only see it", async () => {
    const sent = mockBlocking();
    const { user, unmount } = await renderBlocked();
    await user.click(screen.getByRole("radio", { name: /Play a short message/ }));
    await user.type(screen.getByLabelText("Message"), "Not today, thanks.");
    await user.click(screen.getByRole("checkbox", { name: "Block likely spam automatically" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent.settings).toEqual([{ action: "message", message: "Not today, thanks.", auto_block: true }]));
    unmount();

    await renderBlocked(makeMe("receptionist"));
    expect(screen.getByText("Only owners and admins can change this.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Hang up/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});

describe("PlatformBlockedNumbersPage", () => {
  it("keeps a blocklist for every organisation", async () => {
    const added: EntryInput[] = [];
    server.use(
      http.get("/api/system/call-blocking", () => HttpResponse.json({ entries: [makeEntry({ kind: "prefix", number: "+882", note: null, source: "manual" })] })),
      http.post("/api/system/call-blocking/entries", async ({ request }) => {
        const body = (await request.json()) as EntryInput;
        added.push(body);
        return HttpResponse.json(makeEntry({ id: 5, number: body.number, kind: body.kind }), { status: 201 });
      }),
    );
    const { user } = renderPage(<PlatformBlockedNumbersPage />, { path: "/settings/platform-blocked-numbers", me: makeMe("super_admin") });
    const table = await screen.findByRole("table", { name: "Blocked numbers" });
    expect(within(table).getByText("+882")).toBeInTheDocument();
    expect(within(table).getByText("Prefix")).toBeInTheDocument();
    expect(screen.queryByLabelText("List")).not.toBeInTheDocument(); // no allow list here
    await user.selectOptions(screen.getByLabelText("Match"), "prefix");
    await user.type(screen.getByLabelText("Prefix"), "+881");
    await user.click(screen.getByRole("button", { name: "Block" }));
    await waitFor(() => expect(added).toEqual([{ number: "+881", kind: "prefix", list: "block" }]));
  });
});
