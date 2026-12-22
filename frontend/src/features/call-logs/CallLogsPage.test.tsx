import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { server } from "@/test/msw";
import { makeCallLog, makeMe, makeTenant, renderRoutes } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { Me } from "@/types/api";
import { CallDetailRoute } from "./CallDetailSheet";
import { CallLogsPage } from "./CallLogsPage";
import { listItemTexts, mockCallLogDetail, mockCallLogList, mockTenants } from "./test-utils";

const routes: RouteObject[] = [
  { path: "/call-logs", element: <CallLogsPage />, children: [{ path: ":callId", element: <CallDetailRoute /> }] },
];
const renderCallLogs = (path = "/call-logs", me?: Me) => renderRoutes(routes, { path, me });
const firstRow = () => screen.findByRole("link", { name: "Alice Wong" });

describe("CallLogsPage", () => {
  it("sends the URL's filters with the list request, dropping blank and invalid ones", async () => {
    const requests = mockCallLogList();
    renderCallLogs("/call-logs?disposition=voicemail&q=acme&caller_name=&date_from=2026-13-40&tenant_id=3&page=x");
    await firstRow();
    // The URL's tenant_id is dropped too: only super admins filter by organisation. A member's requests name the
    // organisation they're using.
    expect(Object.fromEntries(requests.at(-1)!)).toEqual({
      q: "acme",
      disposition: "voicemail",
      page: "1",
      page_size: "25",
      tenant_id: "7",
    });
    expect(screen.getByRole("searchbox", { name: "Search calls" })).toHaveValue("acme");
    expect(screen.getByRole("combobox", { name: "Outcome" })).toHaveTextContent("Message taken");
  });

  it("ignores an unknown outcome", async () => {
    const requests = mockCallLogList();
    renderCallLogs("/call-logs?disposition=bogus");
    await firstRow();
    expect(requests.at(-1)!.has("disposition")).toBe(false);
    expect(screen.queryByRole("list", { name: "Active filters" })).not.toBeInTheDocument();
  });

  it("lists calls with their outcome, transfer and duration", async () => {
    mockCallLogList([
      makeCallLog(),
      makeCallLog({
        id: 102,
        caller_name: null,
        caller_company: null,
        caller_id: "+15550100",
        disposition: "transferred",
        transferred_to_extension: "1001",
        transfer_warm: true,
        duration_seconds: 65,
      }),
    ]);
    renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    const [, first, second] = within(table).getAllByRole("row");
    expect(within(first!).getByText("23 Oct 2026, 10:02")).toBeInTheDocument();
    expect(within(first!).getByText("Wong Trading · +971 50 123 4567")).toBeInTheDocument();
    expect(within(first!).getByText("Billing dispute")).toBeInTheDocument();
    expect(within(first!).getByText("Completed")).toBeInTheDocument();
    expect(within(first!).getByText("3m 12s")).toBeInTheDocument();
    expect(within(second!).getByRole("link", { name: "Unknown caller" })).toHaveAttribute("href", "/call-logs/102");
    expect(within(second!).getByText("Transferred")).toBeInTheDocument();
    expect(within(second!).getByText("(warm)")).toBeInTheDocument();
    expect(within(second!).getByText("1m 05s")).toBeInTheDocument();
    expect(within(table).queryByRole("columnheader", { name: "Organisation" })).not.toBeInTheDocument();
  });

  it("shows the saved contact's company when the call has none of its own", async () => {
    mockCallLogList([
      makeCallLog({ caller_company: null, contact_company: "Weber GmbH" }),
      makeCallLog({ id: 103, caller_company: "Own Co", contact_company: "Weber GmbH" }),
    ]);
    renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    expect(within(table).getByText("Weber GmbH · +971 50 123 4567")).toBeInTheDocument();
    expect(within(table).getByText("Own Co · +971 50 123 4567")).toBeInTheDocument();
  });

  it("shows a call's last transfer outcome in its outcome cell", async () => {
    mockCallLogList([
      makeCallLog({
        disposition: "voicemail",
        transfer_attempts: [
          { department: "sales", style: "warm", outcome: "declined", notes_due: false },
          { department: "support", style: "warm", outcome: "no_answer", notes_due: false },
        ],
      }),
      makeCallLog({
        id: 102,
        disposition: "transferred",
        transferred_to_extension: "1002",
        transfer_warm: true,
        transfer_attempts: [{ department: "support", style: "warm", outcome: "accepted", notes_due: true }],
      }),
      makeCallLog({
        id: 103,
        disposition: "completed",
        transfer_attempts: [{ department: "sales_team", style: "warm", outcome: "declined", notes_due: false }],
      }),
      makeCallLog({
        id: 104,
        disposition: "transferred",
        transferred_to_extension: "1003",
        transfer_attempts: [{ department: "billing", style: "cold", outcome: "put_through", notes_due: false }],
      }),
      // From before transfers were recorded: as it always showed.
      makeCallLog({ id: 105, disposition: "transferred", transferred_to_extension: "1001", transfer_warm: true }),
    ]);
    renderCallLogs();
    const table = await screen.findByRole("table", { name: "5 calls" });
    const outcomes = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) => within(row).getAllByRole("cell")[4]!.textContent);
    expect(outcomes).toEqual([
      "Message taken Support no answer",
      "Transferred Put through to Support · accepted",
      "Completed Sales team didn't take it",
      "Transferred Put through to Billing",
      "Transferred",
    ]);
  });

  it("says a call's reason in the dashboard's words", async () => {
    mockCallLogList([makeCallLog({ intent_detected: "billing_inquiry" })]);
    renderCallLogs();
    const table = await screen.findByRole("table", { name: "1 call" });
    const [, first] = within(table).getAllByRole("row");
    expect(within(first!).getByText("Billing question")).toBeInTheDocument();
    expect(within(table).queryByText("Billing inquiry")).not.toBeInTheDocument();
  });

  it("marks a test call with a Test badge", async () => {
    mockCallLogList([makeCallLog(), makeCallLog({ id: 102, caller_name: "Keevah test call", is_test: true })]);
    renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    const [, first, second] = within(table).getAllByRole("row");
    expect(within(first!).queryByText("Test")).not.toBeInTheDocument();
    expect(within(second!).getByText("Test")).toBeInTheDocument();
    expect(within(second!).getByText("Completed")).toBeInTheDocument();
  });

  it("marks and filters calls where the caller asked for the receptionist's instructions", async () => {
    const requests = mockCallLogList([
      makeCallLog(),
      makeCallLog({ id: 102, caller_name: "Prober", flagged: true }),
    ]);
    const { user } = renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    const [, first, second] = within(table).getAllByRole("row");
    expect(within(first!).queryByText("Asked for instructions")).not.toBeInTheDocument();
    expect(within(second!).getByText("Asked for instructions")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "More filters" }));
    await user.click(
      screen.getByRole("checkbox", { name: "Only calls where the caller asked for the receptionist's instructions" }),
    );
    await waitFor(() => expect(requests.at(-1)!.get("flagged")).toBe("true"));
    const chips = screen.getByRole("list", { name: "Active filters" });
    expect(chips).toHaveTextContent("Asked for instructions: Yes");
  });

  it("marks and filters calls that needed attention (issue #42)", async () => {
    const requests = mockCallLogList([
      makeCallLog(),
      makeCallLog({ id: 102, caller_name: "Upset caller", needs_attention: true }),
    ]);
    const { user } = renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    const [, first, second] = within(table).getAllByRole("row");
    expect(within(first!).queryByText("Needs attention")).not.toBeInTheDocument();
    expect(within(second!).getByText("Needs attention")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "More filters" }));
    await user.click(screen.getByRole("checkbox", { name: "Only calls that needed attention" }));
    await waitFor(() => expect(requests.at(-1)!.get("needs_attention")).toBe("true"));
    expect(screen.getByRole("list", { name: "Active filters" })).toHaveTextContent("Needs attention: Yes");
  });

  it("badges calls spoken in another language and filters by language (#54)", async () => {
    const requests = mockCallLogList([
      makeCallLog({ id: 101, languages: ["en"] }),
      makeCallLog({ id: 102, caller_name: "Arabic caller", languages: ["ar"] }),
    ]);
    const { user } = renderCallLogs();
    const table = await screen.findByRole("table", { name: "2 calls" });
    const [, first, second] = within(table).getAllByRole("row");
    expect(within(first!).queryByText(/Spoken in/)).not.toBeInTheDocument();
    expect(within(second!).getByText("Spoken in Arabic")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "More filters" }));
    await user.click(screen.getByRole("combobox", { name: "Language" }));
    const names = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(names).toEqual(["Any language", "Arabic", "English", "Hindi", "Urdu", "Tagalog", "French", "Russian", "Chinese"]);
    await user.click(screen.getByRole("option", { name: "Arabic" }));
    await waitFor(() => expect(requests.at(-1)!.get("language")).toBe("ar"));
    expect(screen.getByRole("list", { name: "Active filters" })).toHaveTextContent("Language: Arabic");
  });

  it("pre-fills the language filter from the URL (#54)", async () => {
    const requests = mockCallLogList();
    renderCallLogs("/call-logs?language=ar");
    await waitFor(() => expect(requests.at(-1)!.get("language")).toBe("ar"));
    expect(screen.getByRole("list", { name: "Active filters" })).toHaveTextContent("Language: Arabic");
    expect(screen.getByRole("combobox", { name: "Language" })).toHaveTextContent("Arabic");
  });

  it("writes the search to the URL once typing pauses", async () => {
    const requests = mockCallLogList();
    const { user, router } = renderCallLogs();
    await firstRow();
    await user.type(screen.getByRole("searchbox", { name: "Search calls" }), "acme");
    await waitFor(() => expect(router.state.location.search).toBe("?q=acme"));
    expect(router.state.historyAction).toBe("REPLACE");
    await waitFor(() => expect(requests.at(-1)?.get("q")).toBe("acme"));
    // Debounced: nothing was sent for "a", "ac" or "acm".
    expect(requests.map((p) => p.get("q")).filter(Boolean)).toEqual(["acme"]);
  });

  it("filters by outcome and goes back to page 1", async () => {
    const requests = mockCallLogList([makeCallLog()], 60);
    const { user, router } = renderCallLogs("/call-logs?page=2");
    await firstRow();
    await user.click(screen.getByRole("combobox", { name: "Outcome" }));
    await user.click(await screen.findByRole("option", { name: "Message taken" }));
    await waitFor(() => expect(router.state.location.search).toBe("?disposition=voicemail"));
    await waitFor(() => expect(requests.at(-1)?.get("disposition")).toBe("voicemail"));
    expect(requests.at(-1)?.get("page")).toBe("1");
  });

  it("reveals more filters on demand and applies them", async () => {
    const requests = mockCallLogList();
    const { user, router } = renderCallLogs();
    await firstRow();
    const toggle = screen.getByRole("button", { name: "More filters" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("textbox", { name: "Caller name" })).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    // Organisation is a super-admin filter.
    expect(screen.queryByRole("combobox", { name: "Organisation" })).not.toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Caller name" }), "Alice");
    await waitFor(() => expect(router.state.location.search).toBe("?caller_name=Alice"));
    await waitFor(() => expect(requests.at(-1)?.get("caller_name")).toBe("Alice"));
  });

  it("opens the more filters panel when one of them is already set", async () => {
    mockCallLogList();
    renderCallLogs("/call-logs?reference_number=INV-221");
    await firstRow();
    expect(screen.getByRole("button", { name: "More filters" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("textbox", { name: "Reference" })).toHaveValue("INV-221");
  });

  it("doesn't apply a date range that ends before it starts", async () => {
    const requests = mockCallLogList();
    const { router } = renderCallLogs("/call-logs?date_from=2026-10-10");
    await firstRow();
    const to = screen.getByLabelText("To");
    fireEvent.change(to, { target: { value: "2026-10-01" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("“From” must be on or before “To”");
    expect(to).toHaveAttribute("aria-invalid", "true");
    // Well past the debounce: the inverted range must still not have been applied.
    await act(() => new Promise((resolve) => setTimeout(resolve, 450)));
    expect(router.state.location.search).toBe("?date_from=2026-10-10");
    expect(requests.some((p) => p.has("date_to"))).toBe(false);

    fireEvent.change(to, { target: { value: "2026-10-20" } });
    await waitFor(() => expect(router.state.location.search).toBe("?date_from=2026-10-10&date_to=2026-10-20"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await waitFor(() => expect(requests.at(-1)?.get("date_to")).toBe("2026-10-20"));
  });

  it("removes a filter from its chip, and clears them all", async () => {
    mockCallLogList();
    const { user, router } = renderCallLogs("/call-logs?q=acme&disposition=voicemail&date_from=2026-10-01");
    await firstRow();
    const chips = screen.getByRole("list", { name: "Active filters" });
    expect(listItemTexts(chips)).toEqual(["Search: “acme”", "Outcome: Message taken", "From: 01 Oct 2026"]);

    await user.click(within(chips).getByRole("button", { name: "Remove filter: Outcome" }));
    await waitFor(() => expect(router.state.location.search).toBe("?q=acme&date_from=2026-10-01"));
    expect(listItemTexts(chips)).toEqual(["Search: “acme”", "From: 01 Oct 2026"]);
    // Focus moves to the neighbouring chip instead of being lost.
    await waitFor(() => expect(within(chips).getByRole("button", { name: "Remove filter: From" })).toHaveFocus());

    await user.click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(screen.queryByRole("list", { name: "Active filters" })).not.toBeInTheDocument();
    // The inputs follow the URL.
    expect(screen.getByRole("searchbox", { name: "Search calls" })).toHaveValue("");
    expect(screen.getByLabelText("From")).toHaveValue("");
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "1 call" })).toHaveFocus());
  });

  it("keeps rows on screen, dimmed, while the next page loads", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.get("/api/call-logs", async ({ request }) => {
        const page = Number(new URL(request.url).searchParams.get("page"));
        if (page === 2) await gate;
        const items = [makeCallLog({ id: page, caller_name: `Caller on page ${page}` })];
        return HttpResponse.json({ items, total: 60, page, page_size: 25 });
      }),
    );
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const { user, router } = renderCallLogs();
    await screen.findByRole("link", { name: "Caller on page 1" });

    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(router.state.location.search).toBe("?page=2");
    expect(scroll).toHaveBeenCalled();
    const table = screen.getByRole("table");
    await waitFor(() => expect(table).toHaveAttribute("aria-busy", "true"));
    expect(table).toHaveClass("opacity-60");
    expect(screen.getByRole("link", { name: "Caller on page 1" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Updating results" })).toBeInTheDocument();

    release();
    expect(await screen.findByRole("link", { name: "Caller on page 2" })).toBeInTheDocument();
    expect(screen.getByRole("table")).not.toHaveAttribute("aria-busy");
  });

  it("offers to clear the filters when nothing matches", async () => {
    mockCallLogList([]);
    const { user, router } = renderCallLogs("/call-logs?disposition=abandoned");
    expect(await screen.findByText("No calls match these filters")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(await screen.findByText("No calls yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
  });

  it("shows an error with a retry", async () => {
    let fail = true;
    server.use(
      http.get("/api/call-logs", () =>
        fail
          ? HttpResponse.json({ detail: "Database unavailable" }, { status: 500 })
          : HttpResponse.json({ items: [makeCallLog()], total: 1, page: 1, page_size: 25 }),
      ),
    );
    const { user } = renderCallLogs();
    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
    fail = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await firstRow()).toBeInTheDocument();
  });

  it("goes to the last page when ?page= is past the end", async () => {
    const pages: number[] = [];
    server.use(
      http.get("/api/call-logs", ({ request }) => {
        const page = Number(new URL(request.url).searchParams.get("page"));
        pages.push(page);
        return HttpResponse.json({ items: page <= 2 ? [makeCallLog()] : [], total: 30, page, page_size: 25 });
      }),
    );
    const { router } = renderCallLogs("/call-logs?q=acme&page=9");
    await waitFor(() => expect(router.state.location.search).toBe("?q=acme&page=2"));
    expect(router.state.historyAction).toBe("REPLACE");
    await firstRow();
    expect(pages).toEqual([9, 2]);
    expect(screen.queryByText("No calls match these filters")).not.toBeInTheDocument();
  });

  it("hides Export CSV without calls.export", async () => {
    mockCallLogList();
    renderCallLogs("/call-logs", makeMe("staff"));
    await firstRow();
    expect(screen.queryByRole("link", { name: /export/i })).not.toBeInTheDocument();
  });

  it("names a department-limited person's departments", async () => {
    mockCallLogList();
    const me = makeMe("staff");
    renderCallLogs("/call-logs", { ...me, active: { ...me.active!, departments: ["billing", "support"] } });
    await firstRow();
    expect(
      screen.getByText("You see calls for Billing and Support only. Calls with no department aren't shown."),
    ).toBeInTheDocument();
  });

  it("links admins to a CSV export of the active filters, without the page", async () => {
    mockCallLogList([makeCallLog()], 60);
    renderCallLogs("/call-logs?disposition=voicemail&q=acme&page=2");
    const link = await screen.findByRole("link", { name: "Export CSV" });
    expect(link).toHaveAttribute("href", "/api/call-logs/export?q=acme&disposition=voicemail&tenant_id=7");
    expect(link).toHaveAttribute("download");
  });

  it("lets super admins see and filter by organisation", async () => {
    const requests = mockCallLogList([makeCallLog({ tenant_id: 8 })]);
    mockTenants();
    const { user, router } = renderCallLogs("/call-logs?tenant_id=8", makeMe("super_admin"));
    const table = await screen.findByRole("table", { name: "1 call" });
    expect(within(table).getByRole("columnheader", { name: "Organisation" })).toBeInTheDocument();
    expect(await within(table).findByText("Globex")).toBeInTheDocument();
    expect(requests.at(-1)?.get("tenant_id")).toBe("8");
    expect(listItemTexts(screen.getByRole("list", { name: "Active filters" }))).toEqual(["Organisation: Globex"]);

    // The panel starts open because an organisation filter is set.
    expect(screen.getByRole("button", { name: "More filters" })).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("combobox", { name: "Organisation" }));
    await user.click(await screen.findByRole("option", { name: "Acme Corp" }));
    await waitFor(() => expect(router.state.location.search).toBe("?tenant_id=7"));
  });

  it("reads a super admin's times in the filtered organisation's zone, else in their own", async () => {
    mockCallLogList([makeCallLog({ tenant_id: 8 })]);
    mockTenants([makeTenant(), makeTenant({ id: 8, name: "Globex", subdomain: "globex", time_zone: "Asia/Dubai" })]);
    const operator = makeMe("super_admin", { time_zone: "UTC" });
    const filtered = renderCallLogs("/call-logs?tenant_id=8", operator);
    expect(await screen.findByText("23 Oct 2026, 14:02")).toBeInTheDocument(); // 10:02 UTC is 14:02 in Dubai
    expect(screen.getByText(/Times are in GST./)).toBeInTheDocument();
    filtered.unmount();

    renderCallLogs("/call-logs", operator);
    expect(await screen.findByText("23 Oct 2026, 10:02")).toBeInTheDocument();
    expect(screen.getByText(/Times are in UTC./)).toBeInTheDocument();
  });

  it("opens a call in the sheet, keeping the filters, and highlights its row", async () => {
    mockCallLogList();
    mockCallLogDetail();
    const { user, router } = renderCallLogs("/call-logs?q=alice");
    await user.click(await firstRow());
    expect(router.state.location.pathname).toBe("/call-logs/101");
    expect(router.state.location.search).toBe("?q=alice");
    expect(await screen.findByRole("dialog", { name: "Alice Wong" })).toBeInTheDocument();
    // The list behind the modal sheet is hidden from assistive tech, so look past that.
    const row = screen.getByRole("link", { name: "Alice Wong", hidden: true }).closest("tr");
    expect(row).toHaveAttribute("aria-current", "true");
  });

  it("renders caller-supplied text as text", async () => {
    mockCallLogList([
      makeCallLog({ caller_name: "<script>alert(1)</script>", caller_company: '<img src="x" onerror="alert(1)">' }),
    ]);
    renderCallLogs();
    expect(await screen.findByRole("link", { name: "<script>alert(1)</script>" })).toBeInTheDocument();
    expect(screen.getByText('<img src="x" onerror="alert(1)"> · +971 50 123 4567')).toBeInTheDocument();
    expect(document.querySelector("script, img")).toBeNull();
  });
});

describe("Export CSV tap target", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    mockCallLogList([makeCallLog()], 60);
    renderCallLogs("/call-logs");
    const link = await screen.findByRole("link", { name: "Export CSV" });
    expect(link.classList.contains("min-h-11")).toBe(expected);
  });
});
