import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { afterEach, describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { reportKeys } from "@/features/reports/api";
import { templateKeys } from "@/features/reports/templates";
import type { CallerFound, CallerSearch } from "./api";
import { looksLikeNumber } from "./api";
import { CallerDataPage } from "./CallerDataPage";

afterEach(() => {
  toast.dismiss();
});

const base = "/api/tenants/7/caller-data";

function makeCaller(overrides: Partial<CallerFound> = {}): CallerFound {
  return {
    numbers: ["050 123 4567"],
    on_call_now: false,
    opted_out: false,
    sources: [
      {
        key: "calls",
        label: "Calls, transcripts, summaries and messages",
        count: 2,
        kept: 0,
        summary: "2 calls · 2 with a transcript · 2 with a summary · 1 message",
        items: [
          { when: "2026-11-10T09:00:00", title: "Message taken", detail: "billing", tags: ["Transcript", "Message"], link: "/call-logs/4", kept: null },
          { when: "2026-11-09T09:00:00", title: "Answered", detail: null, tags: ["Summary"], link: "/call-logs/3", kept: null },
        ],
      },
      {
        key: "contacts",
        label: "Contacts",
        count: 1,
        kept: 1,
        summary: null,
        items: [
          { when: null, title: "Sara Khan", detail: "050 123 4567", tags: ["Added by your staff"], link: null, kept: "Added by your staff: remove it on Contacts if it should go" },
        ],
      },
      {
        key: "appointments",
        label: "Appointments",
        count: 1,
        kept: 0,
        summary: "The events stay in your organisation's calendar (Google or Outlook)",
        items: [{ when: "2026-11-20T09:00:00", title: "Boiler service", detail: "Booked", tags: [], link: null, kept: null }],
      },
      { key: "webhook_deliveries", label: "Webhook deliveries", count: 0, kept: 0, summary: null, items: [] },
    ],
    ...overrides,
  };
}

function mockApi(found: CallerSearch = { caller: makeCaller(), matches: null, opt_outs: 0 }) {
  const sent = { searches: [] as unknown[], erased: [] as unknown[], optOuts: [] as unknown[], exports: 0 };
  server.use(
    http.post(`${base}/search`, async ({ request }) => {
      sent.searches.push(await request.json());
      return HttpResponse.json(found);
    }),
    http.post(`${base}/export`, () => {
      sent.exports += 1;
      return HttpResponse.json({ request_id: "req_1", calls: [] });
    }),
    http.post(`${base}/erase`, async ({ request }) => {
      const body = (await request.json()) as { confirm: string };
      sent.erased.push(body);
      if (body.confirm !== "0501234567") {
        return HttpResponse.json({ detail: [{ loc: ["body", "confirm"], msg: "Type the same number again to confirm." }] }, { status: 422 });
      }
      return HttpResponse.json({ request_id: "req_2", erased: { calls: 2, contacts: 0 }, kept: { contacts: 1 }, opted_out: false });
    }),
    http.put(`${base}/opt-out`, async ({ request }) => {
      const body = (await request.json()) as { opted_out: boolean };
      sent.optOuts.push(body);
      return HttpResponse.json(makeCaller({ opted_out: body.opted_out }));
    }),
  );
  return sent;
}

async function searchFor(text: string) {
  const user = userEvent.setup();
  const { queryClient } = renderPage(<CallerDataPage />, { path: "/settings/caller-data", me: makeMe("admin") });
  await user.type(await screen.findByLabelText("Phone number or name"), text);
  await user.click(screen.getByRole("button", { name: "Search" }));
  return Object.assign(user, { queryClient });
}

describe("CallerDataPage", () => {
  it("searches by number and lists what it found, with what Erase keeps", async () => {
    const sent = mockApi();
    await searchFor("050 123 4567");
    const caller = await screen.findByRole("region", { name: "050 123 4567" });
    expect(sent.searches).toEqual([{ number: "050 123 4567" }]);
    expect(within(caller).getByText("2 calls · 2 with a transcript · 2 with a summary · 1 message")).toBeInTheDocument();
    expect(within(caller).getByRole("link", { name: "Message taken" })).toHaveAttribute("href", "/call-logs/4");
    expect(within(caller).getByText(/Kept: Added by your staff/)).toBeInTheDocument();
    expect(within(caller).getByRole("region", { name: /Webhook deliveries/ })).toHaveTextContent("None");
  });

  it("searches a name and opens one of the numbers it found", async () => {
    const sent = mockApi({
      caller: null,
      matches: [{ number: "050 123 4567", names: ["Sara Khan"], calls: 3, last_call: "2026-11-10T09:00:00" }],
      opt_outs: 0,
    });
    const user = await searchFor("Sara");
    const table = await screen.findByRole("table", { name: "Numbers that gave this name" });
    expect(within(table).getByText("Sara Khan")).toBeInTheDocument();
    await user.click(within(table).getByRole("button", { name: "Open 050 123 4567" }));
    await waitFor(() => expect(sent.searches).toEqual([{ name: "Sara" }, { number: "050 123 4567" }]));
  });

  it("erases only once the number is typed again", async () => {
    const sent = mockApi();
    const user = await searchFor("050 123 4567");
    const erase = await screen.findByRole("region", { name: "Erase this caller's data" });
    expect(erase).toHaveTextContent("1 thing your staff added");
    expect(erase).toHaveTextContent("Their appointments stay in your organisation's calendar (Google or Outlook)");
    await user.click(within(erase).getByRole("button", { name: "Erase this caller's data" }));
    expect(within(erase).getByText("Type the number to confirm.")).toBeInTheDocument();
    expect(sent.erased).toHaveLength(0);

    await user.type(within(erase).getByLabelText("Type the number to confirm"), "0501234560");
    await user.click(within(erase).getByRole("button", { name: "Erase this caller's data" }));
    expect(await within(erase).findByText("Type the same number again to confirm.")).toBeInTheDocument();

    await user.clear(within(erase).getByLabelText("Type the number to confirm"));
    await user.type(within(erase).getByLabelText("Type the number to confirm"), "0501234567");
    await user.click(within(erase).getByLabelText("Don't record or transcribe this number from now on"));
    await user.click(within(erase).getByRole("button", { name: "Erase this caller's data" }));
    await waitFor(() => expect(sent.erased).toHaveLength(2));
    expect(sent.erased[1]).toEqual({ number: "050 123 4567", confirm: "0501234567", opt_out: true });
    await waitFor(() => expect(sent.searches).toHaveLength(2)); // looked again after the erase
  });

  it("asks again for the report templates and downloads once a caller is erased (some went with them)", async () => {
    mockApi();
    const user = await searchFor("050 123 4567");
    user.queryClient.setQueryData(templateKeys.list(7), { mine: [], shared: [] });
    user.queryClient.setQueryData(reportKeys.exports(7), []);
    const erase = await screen.findByRole("region", { name: "Erase this caller's data" });
    await user.type(within(erase).getByLabelText("Type the number to confirm"), "0501234567");
    await user.click(within(erase).getByRole("button", { name: "Erase this caller's data" }));
    await waitFor(() => expect(user.queryClient.getQueryState(templateKeys.list(7))?.isInvalidated).toBe(true));
    expect(user.queryClient.getQueryState(reportKeys.exports(7))?.isInvalidated).toBe(true);
  });

  it("stops recording and transcribing a number, and starts again", async () => {
    const sent = mockApi();
    const user = await searchFor("050 123 4567");
    await user.click(await screen.findByRole("button", { name: "Don't record or transcribe this number" }));
    expect(await screen.findByText("Not recorded or transcribed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Record and transcribe this number again" }));
    await waitFor(() => expect(sent.optOuts).toEqual([
      { number: "050 123 4567", opted_out: true },
      { number: "050 123 4567", opted_out: false },
    ]));
  });

  it("says when the caller is on a call now", async () => {
    mockApi({ caller: makeCaller({ on_call_now: true }), matches: null, opt_outs: 2 });
    await searchFor("0501234567");
    expect(await screen.findByText("On a call now")).toBeInTheDocument();
    expect(screen.getByText(/2 numbers aren't recorded or transcribed here/)).toBeInTheDocument();
  });
});

describe("looksLikeNumber", () => {
  it.each([
    ["050 123 4567", true],
    ["+44 7700 900123", true],
    ["Sara Khan", false],
    ["1234", false],
    ["Room 1234567", false],
  ])("%s → %s", (text, expected) => {
    expect(looksLikeNumber(text)).toBe(expected);
  });
});
