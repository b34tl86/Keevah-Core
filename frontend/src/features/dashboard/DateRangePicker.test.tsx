import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DateRangePicker } from "./DateRangePicker";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 24, 12)); // Saturday 24 October 2026
});
afterEach(() => vi.useRealTimers());

function setup(value = { range: "today" as const }) {
  const onChange = vi.fn();
  render(<DateRangePicker value={value} onChange={onChange} />);
  return { onChange, user: userEvent.setup() };
}

async function openCalendar(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: /Choose dates/ }));
  return screen.findByRole("dialog", { name: "Choose dates" });
}

describe("DateRangePicker", () => {
  it("offers the quick ranges", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "7 days" }));
    expect(onChange).toHaveBeenCalledWith({ range: "7d" });
    expect(screen.getByRole("button", { name: "Today" })).toHaveAttribute("aria-pressed", "true");
  });

  it("picks a range on the calendar", async () => {
    const { onChange, user } = setup();
    const dialog = await openCalendar(user);
    await user.click(within(dialog).getByRole("button", { name: "1 October 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "24 October 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "Show" }));
    expect(onChange).toHaveBeenCalledWith({ from: "2026-10-01", to: "2026-10-24" });
  });

  it("the same day twice is a single date", async () => {
    const { onChange, user } = setup();
    const dialog = await openCalendar(user);
    await user.click(within(dialog).getByRole("button", { name: "22 October 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "22 October 2026" }));
    await user.click(within(dialog).getByRole("button", { name: "Show" }));
    expect(onChange).toHaveBeenCalledWith({ from: "2026-10-22", to: "2026-10-22" });
  });

  it("doesn't offer days that haven't happened", async () => {
    const { user } = setup();
    const dialog = await openCalendar(user);
    expect(within(dialog).getByRole("button", { name: "25 October 2026" })).toBeDisabled();
  });

  it("refuses a date that doesn't exist", async () => {
    const { onChange, user } = setup();
    const dialog = await openCalendar(user);
    await user.type(within(dialog).getByLabelText("From"), "31/02/2026");
    await user.type(within(dialog).getByLabelText("To"), "05/03/2026");
    await user.click(within(dialog).getByRole("button", { name: "Show" }));
    expect(within(dialog).getByText("Enter a real date.")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("refuses a future date typed in", async () => {
    const { onChange, user } = setup();
    const dialog = await openCalendar(user);
    await user.type(within(dialog).getByLabelText("From"), "20/10/2026");
    await user.type(within(dialog).getByLabelText("To"), "30/10/2026");
    await user.click(within(dialog).getByRole("button", { name: "Show" }));
    expect(within(dialog).getByText("That's in the future.")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers this month and last month", async () => {
    const { onChange, user } = setup();
    const dialog = await openCalendar(user);
    await user.click(within(dialog).getByRole("button", { name: "Last month" }));
    expect(onChange).toHaveBeenCalledWith({ from: "2026-09-01", to: "2026-09-30" });
    const again = await openCalendar(user);
    await user.click(within(again).getByRole("button", { name: "This month" }));
    expect(onChange).toHaveBeenLastCalledWith({ from: "2026-10-01", to: "2026-10-24" });
  });

  it("shows the chosen dates on the button", () => {
    setup({ from: "2026-10-01", to: "2026-10-24" } as never);
    expect(screen.getByRole("button", { name: /1 Oct – 24 Oct 2026/ })).toBeInTheDocument();
  });
});
