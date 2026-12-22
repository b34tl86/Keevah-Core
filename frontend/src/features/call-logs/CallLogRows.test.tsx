import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { server } from "@/test/msw";
import { resetWidth, setWidth } from "@/test/width";
import { makeCallLog, makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { CallDetailRoute } from "./CallDetailSheet";
import { CallLogsPage } from "./CallLogsPage";
import { mockCallLogList, mockTenants } from "./test-utils";

const routes: RouteObject[] = [
  { path: "/call-logs", element: <CallLogsPage />, children: [{ path: ":callId", element: <CallDetailRoute /> }] },
];
const renderCallLogs = (path = "/call-logs", me?: Me) => renderRoutes(routes, { path, me });

beforeEach(() => setWidth(375));
afterEach(resetWidth);

const message = (overrides = {}) =>
  makeCallLog({ id: 201, caller_name: "Bea Cruz", disposition: "voicemail", callback_number: "+971509876543", ...overrides });

describe("Call logs as rows on a phone", () => {
  it("lists rows, not a table, with the name, the reason and the outcome", async () => {
    mockCallLogList();
    renderCallLogs();
    const link = await screen.findByRole("link", { name: /Alice Wong/ });
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(link).toHaveAttribute("href", "/call-logs/101");
    expect(link).toHaveAttribute("data-call-id", "101");
    expect(within(link).getByText("Billing dispute")).toBeInTheDocument();
    expect(within(link).getByText("Completed")).toBeInTheDocument();
    expect(within(link).getByText("3m 12s")).toBeInTheDocument();
  });

  it("keeps the table from 768 px", async () => {
    setWidth(1024);
    mockCallLogList();
    renderCallLogs();
    expect(await screen.findByRole("table", { name: "1 call" })).toBeInTheDocument();
  });

  it("has Call back and Mark returned in a voicemail's menu, and marking sends it with a toast", async () => {
    mockCallLogList([message()]);
    const marked: string[] = [];
    server.use(
      http.post("/api/call-logs/:id/returned", ({ params, request }) => {
        marked.push(`${params.id} ${new URL(request.url).searchParams.get("tenant_id")}`);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderCallLogs();
    await user.click(await screen.findByRole("button", { name: "Actions for Bea Cruz" }));
    expect(await screen.findByRole("menuitem", { name: "Call back" })).toHaveAttribute("href", "tel:+971509876543");
    await user.click(screen.getByRole("menuitem", { name: "Mark returned" }));
    await screen.findByText("Marked as returned");
    expect(marked).toEqual(["201 7"]);
  });

  it("marks a super admin's row with the row's own organisation", async () => {
    mockTenants([makeTenant(), makeTenant({ id: 8, name: "Globex", subdomain: "globex" })]);
    mockCallLogList([message({ tenant_id: 8 })]);
    server.use(http.get("/api/board", () => HttpResponse.json({ organisations: [] })));
    const marked: string[] = [];
    server.use(
      http.post("/api/call-logs/:id/returned", ({ request }) => {
        marked.push(new URL(request.url).searchParams.get("tenant_id") ?? "");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderCallLogs("/call-logs", makeMe("super_admin"));
    await user.click(await screen.findByRole("button", { name: "Actions for Bea Cruz" }));
    await user.click(await screen.findByRole("menuitem", { name: "Mark returned" }));
    await waitFor(() => expect(marked).toEqual(["8"]));
  });

  it("names the menu by the caller's number when there is no name", async () => {
    mockCallLogList([message({ caller_name: "", caller_id: "+971501234567" })]);
    renderCallLogs();
    expect(await screen.findByRole("button", { name: "Actions for +971 50 123 4567" })).toBeInTheDocument();
  });

  it("gives a withheld caller with nothing to mark neither action nor menu", async () => {
    mockCallLogList([makeCallLog({ caller_id: "", caller_name: "Withheld Wendy" })]);
    renderCallLogs();
    await screen.findByRole("link", { name: /Withheld Wendy/ });
    expect(screen.queryByRole("button", { name: "Actions for Withheld Wendy" })).not.toBeInTheDocument();
  });

  it("counts filters on the Filter button, not the search, and a removed chip refetches without it", async () => {
    const requests = mockCallLogList();
    const { user } = renderCallLogs("/call-logs?disposition=voicemail&q=acme");
    await screen.findByRole("link", { name: /Alice Wong/ });
    expect(screen.getByRole("button", { name: "Filter (1)" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search calls" })).toHaveValue("acme");
    await user.click(screen.getByRole("button", { name: "Remove filter: Outcome" }));
    await waitFor(() => expect(requests.at(-1)!.has("disposition")).toBe(false));
    expect(screen.getByRole("button", { name: "Filter" })).toBeInTheDocument();
  });

  it("opens the filters in a sheet that Show calls closes", async () => {
    mockCallLogList();
    const { user } = renderCallLogs();
    await screen.findByRole("link", { name: /Alice Wong/ });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const sheet = await screen.findByRole("dialog", { name: "Filter calls" });
    expect(within(sheet).getByRole("combobox", { name: "Outcome" })).toBeInTheDocument();
    expect(within(sheet).queryByRole("searchbox")).not.toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "Show calls" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("Meetings in the call list", () => {
  it("badges a meeting row, and only that row", async () => {
    mockCallLogList([
      makeCallLog({ id: 301, caller_name: "Mia Meeting", kind: "meeting" }),
      makeCallLog({ id: 302, caller_name: "Cal Call", kind: "call" }),
    ]);
    renderCallLogs();
    const meeting = await screen.findByRole("link", { name: /Mia Meeting/ });
    expect(within(meeting).getByText("Meeting")).toBeInTheDocument();
    expect(within(await screen.findByRole("link", { name: /Cal Call/ })).queryByText("Meeting")).not.toBeInTheDocument();
  });

  it("shows a Meetings chip for ?meetings=true and asks the API for it", async () => {
    const requests = mockCallLogList();
    renderCallLogs("/call-logs?meetings=true");
    await screen.findByRole("link", { name: /Alice Wong/ });
    expect(screen.getByRole("button", { name: "Remove filter: Meetings" })).toBeInTheDocument();
    expect(requests.at(-1)!.get("meetings")).toBe("true");
  });
});

describe("A saved contact's company on a phone", () => {
  it("shows the contact's company under the name when the call has none of its own", async () => {
    mockCallLogList([makeCallLog({ id: 301, caller_name: "Johann Weber", caller_company: null, contact_company: "Weber GmbH" })]);
    renderCallLogs();
    const link = await screen.findByRole("link", { name: /Johann Weber/ });
    expect(within(link).getByText("Weber GmbH")).toBeInTheDocument();
  });

  it("prefers the company the caller gave on the call", async () => {
    mockCallLogList([makeCallLog({ id: 302, caller_name: "Johann Weber", caller_company: "Own Co", contact_company: "Weber GmbH" })]);
    renderCallLogs();
    const link = await screen.findByRole("link", { name: /Johann Weber/ });
    expect(within(link).getByText("Own Co")).toBeInTheDocument();
    expect(within(link).queryByText("Weber GmbH")).not.toBeInTheDocument();
  });
});
