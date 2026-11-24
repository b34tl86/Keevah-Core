import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderPage } from "@/test/render";
import { PutThrough } from "./PutThrough";

/** Each row as its label, count and share, e.g. "Billing3 75%". */
const rows = (panel: HTMLElement) => within(panel).getAllByRole("listitem").map((li) => li.textContent);

describe("PutThrough", () => {
  it("puts departments and people on two tabs, departments first", () => {
    renderPage(<PutThrough departments={{ billing: 3, sales: 1 }} people={{ "Sam Lee": 2 }} />);
    const section = screen.getByRole("region", { name: "Put through" });
    const tablist = within(section).getByRole("tablist", { name: "Put through" });
    const [departments, people] = within(tablist).getAllByRole("tab");
    expect(departments).toHaveAccessibleName("Put through to staff 4 calls");
    expect(people).toHaveAccessibleName("Put through to people 2 calls");
    expect(departments).toHaveAttribute("aria-selected", "true");
    expect(people).toHaveAttribute("aria-selected", "false");

    const panel = screen.getByRole("tabpanel", { name: "Put through to staff 4 calls" });
    expect(rows(panel)).toEqual(["Billing3 75%", "Sales1 25%"]);
    expect(screen.queryByRole("tabpanel", { name: /to people/ })).not.toBeInTheDocument();
  });

  it("shows the people callers asked for by name on the People tab", async () => {
    const { user } = renderPage(<PutThrough departments={{ billing: 3 }} people={{ "Sam Lee": 2, "John Smith": 1 }} />);
    await user.click(screen.getByRole("tab", { name: /to people/ }));

    expect(screen.getByRole("tab", { name: /to people/ })).toHaveAttribute("aria-selected", "true");
    expect(rows(screen.getByRole("tabpanel", { name: "Put through to people 3 calls" }))).toEqual(["Sam Lee2 67%", "John Smith1 33%"]);
    expect(screen.queryByRole("tabpanel", { name: /to staff/ })).not.toBeInTheDocument();
  });

  it("moves between tabs with the arrow keys, Home and End, with only the chosen tab in the Tab order", async () => {
    const { user } = renderPage(<PutThrough departments={{ billing: 1 }} people={{ "Sam Lee": 1 }} />);
    const departments = screen.getByRole("tab", { name: /to staff/ });
    const people = screen.getByRole("tab", { name: /to people/ });
    expect(departments).toHaveAttribute("tabindex", "0");
    expect(people).toHaveAttribute("tabindex", "-1");

    await user.tab();
    expect(departments).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(people).toHaveFocus();
    expect(people).toHaveAttribute("aria-selected", "true");
    expect(people).toHaveAttribute("tabindex", "0");
    await user.keyboard("{ArrowRight}"); // wraps round
    expect(departments).toHaveFocus();
    await user.keyboard("{End}");
    expect(people).toHaveFocus();
    await user.keyboard("{Home}");
    expect(departments).toHaveFocus();
    expect(departments).toHaveAttribute("aria-selected", "true");
  });

  it("shows at most ten people, the quietest together in the last row", async () => {
    // Person A had 12 calls, Person B 11, down to Person L with 1.
    const people = Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`Person ${String.fromCharCode(65 + i)}`, 12 - i]));
    const { user } = renderPage(<PutThrough departments={{ billing: 1 }} people={people} />);
    await user.click(screen.getByRole("tab", { name: "Put through to people 78 calls" }));
    const shown = rows(screen.getByRole("tabpanel", { name: "Put through to people 78 calls" }));
    expect(shown).toHaveLength(10);
    expect(shown[0]).toMatch(/^Person A12 /);
    expect(shown[8]).toMatch(/^Person I4 /);
    expect(shown[9]).toMatch(/^3 other people6 /);
  });

  it("opens on People when nobody was put through to a department", () => {
    renderPage(<PutThrough departments={{}} people={{ "Sam Lee": 2 }} />);
    expect(screen.getByRole("tab", { name: /to people/ })).toHaveAttribute("aria-selected", "true");
    expect(rows(screen.getByRole("tabpanel", { name: "Put through to people 2 calls" }))).toEqual(["Sam Lee2 100%"]);
  });

  it("stays the same size whichever tab is chosen, so nothing below it moves", async () => {
    const { user } = renderPage(<PutThrough departments={{ billing: 1 }} people={{ "Sam Lee": 2, "John Smith": 1 }} />);
    const [staff, people] = [...document.querySelectorAll<HTMLElement>('[role="tabpanel"]')];
    // Both lists share one place; the one not chosen keeps its room unseen (not removed), so the longer list sets the height.
    expect(staff!.parentElement).toHaveClass("grid");
    expect(people!.parentElement).toBe(staff!.parentElement);
    expect(people).not.toHaveAttribute("hidden");
    expect(people).toHaveStyle({ visibility: "hidden" });

    await user.click(screen.getByRole("tab", { name: /to people/ }));
    expect(staff).not.toHaveAttribute("hidden");
    expect(staff).toHaveStyle({ visibility: "hidden" });
    expect(people).not.toHaveStyle({ visibility: "hidden" });
  });

  it("is the departments list alone, without tabs, when nobody was asked for by name", () => {
    renderPage(<PutThrough departments={{ billing: 1 }} people={{}} />);
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Put through to staff" })).toHaveTextContent("1 call, by department");
  });
});
