import { screen, within } from "@testing-library/react";
import { mockTenants } from "@/features/call-logs/test-utils";
import { makeMe, renderPage } from "@/test/render";
import { DEFAULT_FILTERS } from "./useReportFilters";
import { FilterChips } from "./FilterChips";
import { filtersWith, makeCatalog, makeReportResult } from "./test-utils";

function setup(filters = DEFAULT_FILTERS, me = makeMe("manager")) {
  const onChange = vi.fn();
  const utils = renderPage(<FilterChips reportKey="call_detail" filters={filters} catalog={makeCatalog()} onChange={onChange} />, { me });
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
