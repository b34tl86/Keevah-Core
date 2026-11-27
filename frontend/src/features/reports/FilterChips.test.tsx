import { screen, waitFor, within } from "@testing-library/react";
import { mockTenants } from "@/features/call-logs/test-utils";
import { makeMe, renderPage } from "@/test/render";
import { DEFAULT_FILTERS } from "./useReportFilters";
import { FilterChips } from "./FilterChips";
import type { ReportKey } from "./types";
import { filtersWith, makeCatalog, makeReportResult } from "./test-utils";

function setup(filters = DEFAULT_FILTERS, me = makeMe("manager"), reportKey: ReportKey = "call_detail") {
  const onChange = vi.fn();
  const utils = renderPage(<FilterChips reportKey={reportKey} filters={filters} catalog={makeCatalog()} onChange={onChange} />, { me });
  return { onChange, ...utils };
}
const chips = () => within(screen.getByRole("list", { name: "Filters" })).getAllByRole("button").map((b) => b.textContent);

it("shows the same chips as the printed report", () => {
  setup();
  expect(chips()).toEqual(makeReportResult().chips);
});
it("changes a choice straight away", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  await user.click(screen.getByRole("button", { name: "After hours only" }));
  const dialog = screen.getByRole("dialog", { name: "Change hours" });
  await user.click(within(dialog).getByRole("radio", { name: "Business hours only" }));
  expect(onChange).toHaveBeenLastCalledWith({ hours: "business" });
});
it("lists the hours in order and puts focus on the chosen one, as a radio group does (F8)", async () => {
  const { user } = setup(filtersWith({ hours: "after" }));
  await user.click(screen.getByRole("button", { name: "After hours only" }));
  const dialog = screen.getByRole("dialog", { name: "Change hours" });
  const radios = within(dialog).getAllByRole("radio");
  expect(radios.map((r) => r.closest("label")?.textContent)).toEqual(["All hours", "Business hours only", "After hours only"]);
  expect(within(dialog).getByRole("radio", { name: "After hours only" })).toBeChecked();
  expect(within(dialog).getByRole("radio", { name: "After hours only" })).toHaveFocus();
});
it("removes a filter and puts focus on Add filter", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  await user.click(screen.getByRole("button", { name: "After hours only" }));
  await user.click(screen.getByRole("button", { name: "Remove filter" }));
  expect(onChange).toHaveBeenLastCalledWith({ hours: "all" });
  expect(screen.getByRole("button", { name: "Add filter" })).toHaveFocus();
});
it("edits departments from the catalog's list, No department included", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Departments: all (2)" }));
  const dialog = screen.getByRole("dialog", { name: "Change departments" });
  expect(within(dialog).getAllByRole("checkbox").map((c) => c.getAttribute("aria-label"))).toEqual(["Sales", "Support", "No department"]);
  await user.click(within(dialog).getByRole("checkbox", { name: "Support" }));
  expect(onChange).toHaveBeenLastCalledWith({ departments: ["support"] });
  expect(within(dialog).queryByRole("button", { name: "Remove filter" })).not.toBeInTheDocument(); // always shown
});
it("adds a ticked department after the ones already chosen, never sorted (F3)", async () => {
  const { onChange, user } = setup(filtersWith({ departments: ["support"] }));
  await user.click(screen.getByRole("button", { name: "Departments: Support" }));
  await user.click(within(screen.getByRole("dialog", { name: "Change departments" })).getByRole("checkbox", { name: "Sales" }));
  expect(onChange).toHaveBeenLastCalledWith({ departments: ["support", "sales"] });
});
it("adds a flag from the menu at once", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Likely spam" }));
  expect(onChange).toHaveBeenLastCalledWith({ spam: true });
});
it("a filter picked from the menu waits as a chip, and goes if closed unchanged", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Outcomes" }));
  expect(screen.getByRole("dialog", { name: "Change outcomes" })).toBeInTheDocument();
  expect(chips()).toContain("Outcomes");
  await user.keyboard("{Escape}");
  expect(chips()).not.toContain("Outcomes");
  expect(onChange).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Add filter" })).toHaveFocus();
});
it("leaves focus where the person clicked when they leave a waiting chip", async () => {
  const { user } = renderPage(
    <>
      <FilterChips reportKey="call_detail" filters={DEFAULT_FILTERS} catalog={makeCatalog()} onChange={vi.fn()} />
      <input aria-label="Elsewhere" />
    </>,
    { me: makeMe("manager") },
  );
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Hours" }));
  await user.click(screen.getByRole("textbox", { name: "Elsewhere" }));
  expect(chips()).not.toContain("Hours");
  expect(screen.getByRole("textbox", { name: "Elsewhere" })).toHaveFocus();
});
it("applies a caller number with its match", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller number" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller number" });
  await user.type(within(dialog).getByLabelText("Number"), "+9715");
  await user.click(within(dialog).getByRole("radio", { name: "Starts with" }));
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ caller_number: "+9715", caller_match: "starts_with" });
});
it("won't apply a longest call shorter than the shortest", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Call length" }));
  const dialog = screen.getByRole("dialog", { name: "Change call length" });
  await user.type(within(dialog).getByLabelText("Shortest (seconds)"), "30");
  await user.type(within(dialog).getByLabelText("Longest (seconds)"), "10");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("The longest can't be shorter than the shortest.")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});
it("picks custom dates with the dashboard's calendar", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 24, 12));
  try {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "Date: last 7 days" }));
    await user.click(screen.getByRole("radio", { name: "Custom dates" }));
    await user.type(screen.getByLabelText("From"), "01/11/2026");
    await user.type(screen.getByLabelText("To"), "10/11/2026");
    await user.click(screen.getByRole("button", { name: "Show" }));
    expect(onChange).toHaveBeenLastCalledWith({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  } finally { vi.useRealTimers(); }
});
it("lets a super admin choose an organisation, which clears departments and people", async () => {
  mockTenants();
  const { onChange, user } = setup(DEFAULT_FILTERS, makeMe("super_admin"));
  await user.click(await screen.findByRole("button", { name: "Organisation: all (2)" }));
  await user.click(within(screen.getByRole("dialog", { name: "Change organisation" })).getByRole("radio", { name: "Globex" }));
  expect(onChange).toHaveBeenLastCalledWith({ tenant_id: 8, departments: [], people: [] });
});
it("opens a chip from the keyboard, arrows change the choice, and Escape puts focus back", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  const chip = screen.getByRole("button", { name: "After hours only" });
  chip.focus();
  await user.keyboard("{Enter}");
  const dialog = screen.getByRole("dialog", { name: "Change hours" });
  expect(dialog).toContainElement(document.activeElement as HTMLElement);
  await user.keyboard("{ArrowUp}");
  expect(onChange).toHaveBeenLastCalledWith({ hours: "business" });
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(chip).toHaveFocus();
});
it("removing a filter by keyboard leaves focus on Add filter", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  screen.getByRole("button", { name: "After hours only" }).focus();
  await user.keyboard("{Enter}");
  within(screen.getByRole("dialog", { name: "Change hours" })).getByRole("button", { name: "Remove filter" }).focus();
  await user.keyboard("{Enter}");
  expect(onChange).toHaveBeenLastCalledWith({ hours: "all" });
  expect(screen.getByRole("button", { name: "Add filter" })).toHaveFocus();
});
it("takes a pasted list, says what it read, and applies only the numbers", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller numbers" });
  await user.type(within(dialog).getByLabelText("Paste numbers, one per line"), "Phone\n0501234567\n0501234568");
  expect(within(dialog).getByRole("status")).toHaveTextContent("2 numbers. 1 line couldn't be read.");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ number_list: ["0501234567", "0501234568"] });
});
it("checks the time of day and the wait before applying", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Time of day" }));
  const dialog = screen.getByRole("dialog", { name: "Change time of day" });
  await user.type(within(dialog).getByLabelText("From"), "09:00");
  await user.type(within(dialog).getByLabelText("To"), "09:00");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("Choose a different end time.")).toBeInTheDocument();
  expect(within(dialog).getByRole("alert")).toHaveTextContent("Choose a different end time.");
  await user.clear(within(dialog).getByLabelText("To"));
  await user.type(within(dialog).getByLabelText("To"), "06:00");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ time_from: "09:00", time_to: "06:00" });
});
it("searches a caller name of 2 to 100 characters", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller name" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller name" });
  await user.type(within(dialog).getByLabelText("Contains"), "S");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("Enter 2 to 100 characters.")).toBeInTheDocument();
  expect(within(dialog).getByRole("alert")).toHaveTextContent("Enter 2 to 100 characters.");
  expect(within(dialog).getByLabelText("Contains")).toHaveAttribute("aria-invalid", "true");
  expect(within(dialog).getByLabelText("Contains")).toHaveAccessibleDescription("Enter 2 to 100 characters.");
  await user.type(within(dialog).getByLabelText("Contains"), "am");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ caller_name: "Sam" });
});
it("searches a company or a reference, trimmed, and refuses one over 100 characters", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Reference" }));
  const dialog = screen.getByRole("dialog", { name: "Change reference" });
  const field = within(dialog).getByLabelText("Contains");
  await user.click(field);
  await user.paste("x".repeat(101));
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(field).toHaveAccessibleDescription("Enter 2 to 100 characters.");
  expect(onChange).not.toHaveBeenCalled();
  await user.clear(field);
  await user.type(field, "  R-1 ");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ caller_reference: "R-1" });
});
it("words the wait's own messages, and applies a shortest and longest wait", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Wait during transfer" }));
  const dialog = screen.getByRole("dialog", { name: "Change wait during transfer" });
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("Enter a shortest or a longest wait.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText("Shortest wait (seconds)"), "30");
  await user.type(within(dialog).getByLabelText("Longest wait (seconds)"), "10");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("The longest wait can't be shorter than the shortest.")).toBeInTheDocument();
  await user.clear(within(dialog).getByLabelText("Longest wait (seconds)"));
  await user.type(within(dialog).getByLabelText("Longest wait (seconds)"), "90");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ min_wait_seconds: 30, max_wait_seconds: 90 });
});
it("asks for both times of day", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Time of day" }));
  const dialog = screen.getByRole("dialog", { name: "Change time of day" });
  expect(within(dialog).getByText("In the organisation's time zone. An end before the start runs past midnight.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText("From"), "09:00");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("Choose a start and an end time.")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});
it("refuses an empty list and one over 5,000 numbers", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller numbers" });
  const box = within(dialog).getByLabelText("Paste numbers, one per line");
  await user.type(box, "anonymous");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(box).toHaveAccessibleDescription("0 numbers. 1 line couldn't be read. Paste or choose at least one number.");
  await user.clear(box);
  await user.click(box);
  await user.paste(Array.from({ length: 5001 }, (_, i) => `05012${String(i).padStart(5, "0")}`).join("\n"));
  expect(within(dialog).getByRole("status")).toHaveTextContent("5,001 numbers");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("A list can have up to 5,000 numbers.")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});
it("reads a chosen file into the box, where it can be changed, and refuses one over 1 MB", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller numbers" });
  const file = within(dialog).getByLabelText("Or choose a file (CSV or text, up to 1 MB)");
  expect(file).toHaveAttribute("accept", ".csv,.txt,text/csv,text/plain");
  await user.upload(file, new File(["x".repeat(1_048_577)], "big.csv", { type: "text/csv" }));
  expect(await within(dialog).findByText("Choose a file of up to 1 MB.")).toBeInTheDocument();
  await user.upload(file, new File(["Phone\n0501234567\n"], "n.csv", { type: "text/csv" }));
  const box = within(dialog).getByLabelText("Paste numbers, one per line");
  await waitFor(() => expect(box).toHaveValue("Phone\n0501234567\n"));
  expect(within(dialog).queryByText("Choose a file of up to 1 MB.")).not.toBeInTheDocument();
  await user.type(box, "0501234568");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ number_list: ["0501234567", "0501234568"] });
});
it("opens a list chip with its numbers in the box", async () => {
  const { user } = setup(filtersWith({ number_list: ["0501234567", "0501234568"] }));
  await user.click(screen.getByRole("button", { name: "Caller numbers: list of 2" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller numbers" });
  expect(within(dialog).getByLabelText("Paste numbers, one per line")).toHaveValue("0501234567\n0501234568");
  expect(within(dialog).getByRole("status")).toHaveTextContent("2 numbers");
});
it("chooses Totals by straight away on Period summary", async () => {
  const { onChange, user } = setup(DEFAULT_FILTERS, makeMe("manager"), "period_summary");
  await user.click(screen.getByRole("button", { name: "Totals by day" }));
  const dialog = screen.getByRole("dialog", { name: "Change totals by" });
  expect(within(dialog).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Day", "Week", "Month"]);
  expect(within(dialog).getByRole("radio", { name: "Day" })).toHaveFocus();
  await user.click(within(dialog).getByRole("radio", { name: "Week" }));
  expect(onChange).toHaveBeenLastCalledWith({ period_by: "week" });
});
