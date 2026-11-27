import { screen } from "@testing-library/react";
import { makeMe, renderPage } from "@/test/render";
import { DEFAULT_FILTERS, parseReportFilters, parseReportView, reportSearchParams, useReportFilters } from "./useReportFilters";

const parse = (qs: string, canFilterTenant = false, departments: string[] | null = null) =>
  parseReportFilters(new URLSearchParams(qs), { canFilterTenant, departments });

it("defaults to the last 7 days with everything else off", () => {
  expect(parse("")).toEqual(DEFAULT_FILTERS);
  expect(DEFAULT_FILTERS).toMatchObject({ range: "last_7_days", hours: "all", departments: [], returned: "all", include_test: false, tenant_id: null, mask_numbers: false });
});
it("keeps a real custom range only", () => {
  expect(parse("range=custom&date_from=2026-11-01&date_to=2026-11-10")).toMatchObject({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  expect(parse("range=custom&date_from=2026-11-10&date_to=2026-11-01")).toMatchObject({ range: "last_7_days", date_from: null, date_to: null });
  expect(parse("range=custom&date_from=2025-01-01&date_to=2026-11-10").range).toBe("last_7_days"); // over 366 days
  expect(parse("range=today&date_from=2026-11-01")).toMatchObject({ range: "today", date_from: null });
  expect(parse("range=bogus").range).toBe("last_7_days");
});
it("keeps custom dates only from 2000 to 2099, as the server does", () => {
  expect(parse("range=custom&date_from=9999-12-30&date_to=9999-12-31").range).toBe("last_7_days");
  expect(parse("range=custom&date_from=0001-01-01&date_to=0001-01-02").range).toBe("last_7_days");
  expect(parse("range=custom&date_from=1999-12-31&date_to=2000-01-01").range).toBe("last_7_days");
  expect(parse("range=custom&date_from=2099-12-31&date_to=2100-01-01").range).toBe("last_7_days");
  expect(parse("range=custom&date_from=2000-01-01&date_to=2000-01-02").range).toBe("custom");
  expect(parse("range=custom&date_from=2099-12-30&date_to=2099-12-31").range).toBe("custom");
});
it("reads lists from repeated params, deduped, without blanks or unknown outcomes", () => {
  expect(parse("departments=sales&departments=none&departments=sales&departments=").departments).toEqual(["sales", "none"]);
  expect(parse("outcomes=voicemail&outcomes=bogus").outcomes).toEqual(["voicemail"]);
  expect(parse("people=Ana%20Kaya&people=Bo%2C%20Lee").people).toEqual(["Ana Kaya", "Bo, Lee"]);
});
it("narrows a department-limited member's departments to theirs (R17)", () => {
  expect(parse("departments=billing&departments=none&departments=support", false, ["support"]).departments).toEqual(["support"]);
  expect(parse("departments=billing", false, ["support"]).departments).toEqual([]);
});
it("keeps whole, non-negative call lengths and drops a max under the min", () => {
  expect(parse("min_seconds=30&max_seconds=10")).toMatchObject({ min_seconds: 30, max_seconds: null });
  expect(parse("min_seconds=-5").min_seconds).toBeNull();
  expect(parse("min_seconds=1.5").min_seconds).toBeNull();
});
it("reads choices and switches; a switch is only 'true'", () => {
  expect(parse("hours=after&callers=staff&caller_number=%2B9715&caller_match=starts_with&returned=not_returned"))
    .toMatchObject({ hours: "after", callers: "staff", caller_number: "+9715", caller_match: "starts_with", returned: "not_returned" });
  expect(parse("needs_attention=true&flagged=true&spam=1&include_test=true&mask_numbers=true"))
    .toMatchObject({ needs_attention: true, flagged: true, spam: false, include_test: true, mask_numbers: true });
  expect(parse(`caller_number=${"1".repeat(80)}`).caller_number).toHaveLength(64);
});
it("lets only super admins choose an organisation", () => {
  expect(parse("tenant_id=8").tenant_id).toBeNull();
  expect(parse("tenant_id=8", true).tenant_id).toBe(8);
  expect(parse("tenant_id=abc", true).tenant_id).toBeNull();
});
it("reads page, sort and direction", () => {
  expect(parseReportView(new URLSearchParams("page=3&sort=started_at&desc=false"))).toEqual({ page: 3, sort: "started_at", desc: false });
  expect(parseReportView(new URLSearchParams("sort=DROP%20TABLE"))).toEqual({ page: 1, sort: null, desc: true });
});
it("keeps only a column the server can sort by, and a page the server takes", () => {
  expect(parseReportView(new URLSearchParams("sort=summary")).sort).toBeNull();
  expect(parseReportView(new URLSearchParams("sort=ai_summary")).sort).toBeNull();
  expect(parseReportView(new URLSearchParams("sort=caller_id")).sort).toBe("caller_id");
  expect(parseReportView(new URLSearchParams("page=999999")).page).toBe(999_999);
  expect(parseReportView(new URLSearchParams("page=1000001")).page).toBe(1); // over the server's 1,000,000
});
it("drops a caller-number sort while numbers are masked", () => {
  expect(parseReportView(new URLSearchParams("sort=caller_id"), true).sort).toBeNull();
  expect(parseReportView(new URLSearchParams("sort=caller_id"), false).sort).toBe("caller_id");
  expect(parseReportView(new URLSearchParams("sort=started_at&desc=false"), true)).toEqual({ page: 1, sort: "started_at", desc: false });
});
it("writes only what differs from the defaults, in a stable order, and reads back the same", () => {
  expect(reportSearchParams(DEFAULT_FILTERS).toString()).toBe("");
  const f = { ...DEFAULT_FILTERS, range: "custom" as const, date_from: "2026-11-01", date_to: "2026-11-10", departments: ["sales", "none"] };
  expect(reportSearchParams(f, { page: 2 }).toString())
    .toBe("range=custom&date_from=2026-11-01&date_to=2026-11-10&departments=sales&departments=none&page=2");
  expect(parse(reportSearchParams(f).toString())).toEqual(f);
});
it("writes dates only for a custom range", () => {
  const leftOver = { ...DEFAULT_FILTERS, range: "today" as const, date_from: "2026-11-01", date_to: "2026-11-10" };
  expect(reportSearchParams(leftOver).toString()).toBe("range=today");
});

it("keeps the new filters in the URL, but never a number list", () => {
  const f = { ...DEFAULT_FILTERS, caller_name: "Sam", time_from: "09:00", time_to: "12:00", min_wait_seconds: 10,
    period_by: "month" as const, number_list: ["+971501234567"] };
  const params = reportSearchParams(f);
  expect(params.toString()).toBe("time_from=09%3A00&time_to=12%3A00&caller_name=Sam&min_wait_seconds=10&period_by=month");
  expect(params.has("number_list")).toBe(false);
  const back = parseReportFilters(params, { canFilterTenant: false, departments: null });
  expect(back).toEqual({ ...f, number_list: [] });
});
it("drops new filters a hand-edited URL gets wrong", () => {
  const parse = (q: string) => parseReportFilters(new URLSearchParams(q), { canFilterTenant: false, departments: null });
  expect(parse("caller_name=a&time_from=09:00&period_by=year&min_wait_seconds=60&max_wait_seconds=10"))
    .toMatchObject({ caller_name: null, time_from: null, time_to: null, period_by: "day", min_wait_seconds: 60, max_wait_seconds: null });
  expect(parse("time_from=09:00&time_to=09:00")).toMatchObject({ time_from: null, time_to: null });
  expect(parse("number_list=0501234567").number_list).toEqual([]);
  expect(parse("caller_company=%20Globex%20&caller_reference=" + "x".repeat(101) + "&time_from=24:00&time_to=06:00"))
    .toMatchObject({ caller_company: "Globex", caller_reference: null, time_from: null, time_to: null });
  expect(parse("time_from=22:00&time_to=06:00&max_wait_seconds=86401")).toMatchObject({ time_from: "22:00", time_to: "06:00", max_wait_seconds: null });
});

function Probe() {
  const { setSort, setFilters, setPage, clearAll } = useReportFilters();
  return (
    <>
      <button onClick={() => setSort("started_at")}>Sort</button>
      <button onClick={() => setFilters({ hours: "after" })}>Hours</button>
      <button onClick={() => setPage(3)}>Page 3</button>
      <button onClick={clearAll}>Clear</button>
    </>
  );
}
it("a filter change goes back to page 1 and keeps the sort; sorting again flips the direction", async () => {
  const { router, user } = renderPage(<Probe />, { path: "/r?page=3" });
  await user.click(screen.getByRole("button", { name: "Sort" }));
  expect(router.state.location.search).toBe("?sort=started_at");
  await user.click(screen.getByRole("button", { name: "Sort" }));
  expect(router.state.location.search).toBe("?sort=started_at&desc=false");
  await user.click(screen.getByRole("button", { name: "Page 3" }));
  await user.click(screen.getByRole("button", { name: "Hours" }));
  expect(router.state.location.search).toBe("?hours=after&sort=started_at&desc=false");
});
it("clearing keeps a super admin's organisation", async () => {
  const { router, user } = renderPage(<Probe />, { path: "/r?hours=after&tenant_id=8", me: makeMe("super_admin") });
  await user.click(screen.getByRole("button", { name: "Clear" }));
  expect(router.state.location.search).toBe("?tenant_id=8");
});
