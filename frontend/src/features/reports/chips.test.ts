import { DEFAULT_FILTERS } from "./useReportFilters";
import { filtersWith, makeCatalog, makeReportResult } from "./test-utils";
import { activeChips, availableChips, chipText, clearChip, maskNumber, periodFilters } from "./chips";

const ctx = { departments: makeCatalog().departments, tenantNames: new Map([[7, "Acme Corp"], [8, "Globex"]]), operator: false };
const text = (kind: Parameters<typeof chipText>[0], f: Partial<typeof DEFAULT_FILTERS>) => chipText(kind, filtersWith(f), ctx);

it("shows the always-on chips for the defaults, exactly as the server sends them", () => {
  expect(activeChips(DEFAULT_FILTERS, ctx).map((c) => c.text)).toEqual(makeReportResult().chips);
  expect(activeChips(DEFAULT_FILTERS, { ...ctx, operator: true }).at(-1)).toEqual({ kind: "organisation", text: "Organisation: all (2)" });
});
it("words dates as the server does", () => {
  expect(text("date", { range: "today" })).toBe("Date: today");
  expect(text("date", { range: "this_month" })).toBe("Date: this month");
  const custom = (date_from: string, date_to: string) => text("date", { range: "custom", date_from, date_to });
  expect(custom("2026-11-24", "2026-11-24")).toBe("Date: 24 Nov 2026");
  expect(custom("2026-11-18", "2026-11-24")).toBe("Date: 18–24 Nov 2026");
  expect(custom("2026-10-28", "2026-11-03")).toBe("Date: 28 Oct – 3 Nov 2026");
  expect(custom("2026-12-28", "2027-01-03")).toBe("Date: 28 Dec 2026 – 3 Jan 2027");
  expect(custom("2026-09-01", "2026-09-30")).toBe("Date: 1–30 Sep 2026");
});
it("words every other filter as the server does", () => {
  expect(text("hours", { hours: "after" })).toBe("After hours only");
  expect(text("departments", { departments: ["sales", "none"] })).toBe("Departments: Sales, No department");
  expect(text("departments", { departments: ["front_desk"] })).toBe("Departments: Front desk");
  expect(chipText("departments", DEFAULT_FILTERS, { ...ctx, departments: [] })).toBe("Departments: all");
  expect(text("people", { people: ["Ann Lee"] })).toBe("Person: Ann Lee");
  expect(text("people", { people: ["Ann Lee", "Bob Ray"] })).toBe("People: Ann Lee, Bob Ray");
  expect(text("outcomes", { outcomes: ["transferred", "voicemail"] })).toBe("Outcomes: Put through, Message taken");
  expect(text("caller_number", { caller_number: "+971501234567" })).toBe("Caller number: +971501234567");
  expect(text("caller_number", { caller_number: "+971501234567", mask_numbers: true })).toBe("Caller number: •••567");
  expect(text("caller_number", { caller_number: "+9715", caller_match: "starts_with" })).toBe("Caller number starts with +9715");
  expect(text("callers", { callers: "staff" })).toBe("Staff only");
  expect(text("callers", { callers: "outside" })).toBe("Outside callers only");
  expect(text("test_calls", { include_test: true })).toBe("Includes test calls");
  expect(text("returned", { returned: "not_returned" })).toBe("Messages: not returned");
  expect(text("length", { min_seconds: 60, max_seconds: 300 })).toBe("Call length: 1:00–5:00");
  expect(text("length", { min_seconds: 60 })).toBe("Call length: at least 1:00");
  expect(text("length", { max_seconds: 300 })).toBe("Call length: at most 5:00");
  expect(text("organisation", { tenant_id: 8 })).toBe("Organisation: Globex");
  expect(activeChips(filtersWith({ needs_attention: true, flagged: true, spam: true, mask_numbers: true }), ctx).slice(4).map((c) => c.text))
    .toEqual(["Needs attention", "Asked for instructions", "Likely spam", "Caller numbers masked"]);
});
it("keeps lists in the order they were chosen, never sorted (F3)", () => {
  expect(text("departments", { departments: ["support", "sales"] })).toBe("Departments: Support, Sales");
  expect(text("people", { people: ["Bob Ray", "Ann Lee"] })).toBe("People: Bob Ray, Ann Lee");
  expect(text("outcomes", { outcomes: ["voicemail", "completed"] })).toBe("Outcomes: Message taken, Answered by Keeva");
});
it("masks a starts-with number too, as the server's mask_number does", () => {
  expect(text("caller_number", { caller_number: "+971 50 555 0715", caller_match: "starts_with", mask_numbers: true }))
    .toBe("Caller number starts with •••715");
  expect([maskNumber("+971 (50) 555-0101"), maskNumber("anonymous"), maskNumber("+-")]).toEqual(["•••101", "anonymous", "+-"]);
  // Any value with digits, in any script, as the server's mask_number (str.isdecimal there, \p{Nd} here).
  expect(["050.123.4567", "0501234567 ext 12", "+971501234567 (mobile)", "٠٥٠١٢٣٤٥٦٧", "x²³"].map(maskNumber))
    .toEqual(["•••567", "•••712", "•••567", "•••٥٦٧", "x²³"]);
});
it("offers only what isn't set yet", () => {
  expect(availableChips(DEFAULT_FILTERS, ctx))
    .toEqual(["hours", "outcomes", "caller_number", "callers", "returned", "length", "needs_attention", "flagged", "spam", "mask"]);
  expect(availableChips(DEFAULT_FILTERS, { ...ctx, operator: true })).not.toContain("organisation");
  expect(availableChips(filtersWith({ hours: "after" }), ctx)).not.toContain("hours");
  expect(clearChip("caller_number")).toEqual({ caller_number: null, caller_match: "exact" });
  expect(clearChip("length")).toEqual({ min_seconds: null, max_seconds: null });
  expect(clearChip("organisation")).toEqual({ tenant_id: null, departments: [], people: [] });
});
it("takes the calendar's dates or a dashboard preset (R23)", () => {
  expect(periodFilters({ from: "2026-11-01", to: "2026-11-10" })).toEqual({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  expect(periodFilters({ range: "7d" })).toEqual({ range: "last_7_days", date_from: null, date_to: null });
  expect(periodFilters({ range: "30d" })).toEqual({ range: "last_30_days", date_from: null, date_to: null });
});
