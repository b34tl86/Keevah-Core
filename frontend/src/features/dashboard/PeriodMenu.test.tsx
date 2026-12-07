import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "@testing-library/react";
import { PeriodMenu } from "./PeriodMenu";
import type { PeriodParams } from "./period";

function setup(value: PeriodParams = { range: "today" }) {
  const onChange = vi.fn();
  const user = userEvent.setup();
  render(<PeriodMenu value={value} onChange={onChange} />);
  return { onChange, user };
}

describe("PeriodMenu", () => {
  it("shows the current period on a 44 px trigger", () => {
    setup({ range: "7d" });
    const trigger = screen.getByRole("button", { name: /Last 7 days/ });
    expect(trigger).toHaveClass("h-11");
  });

  it("choosing 7 days changes the period", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: /Today/ }));
    for (const name of ["Today", "Yesterday", "7 days", "30 days", "Dates…"]) {
      expect(screen.getByRole(name === "Dates…" ? "menuitem" : "menuitemradio", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("menuitemradio", { name: "Today" })).toBeChecked();
    await user.click(screen.getByRole("menuitemradio", { name: "7 days" }));
    expect(onChange).toHaveBeenCalledWith({ range: "7d" });
  });

  it("Dates… opens the calendar, and showing dates changes the period", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: /Today/ }));
    await user.click(screen.getByRole("menuitem", { name: "Dates…" }));
    const from = await screen.findByLabelText("From");
    await user.type(from, "01/01/2026");
    await user.click(screen.getByRole("button", { name: "Show" }));
    expect(onChange).toHaveBeenCalledWith({ from: "2026-01-01", to: "2026-01-01" });
    await waitFor(() => expect(screen.queryByLabelText("From")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: /Today/ })).toHaveFocus();
  });

  it("names chosen dates on the trigger", () => {
    setup({ from: "2026-10-01", to: "2026-10-24" });
    expect(screen.getByRole("button", { name: /1 Oct – 24 Oct 2026/ })).toBeInTheDocument();
  });
});
