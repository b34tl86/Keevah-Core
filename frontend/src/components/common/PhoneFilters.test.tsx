import { screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { renderPage } from "@/test/render";
import { PhoneListBar } from "./PhoneFilters";

function Harness() {
  const [chips, setChips] = useState([
    { key: "a", label: "Status", value: "Active" },
    { key: "b", label: "Role", value: "Admin" },
  ]);
  return (
    <PhoneListBar
      search={<input aria-label="Search" />}
      chips={chips}
      onRemove={(key) => setChips((c) => c.filter((x) => x.key !== key))}
      onClearAll={() => setChips([])}
      title="Filter members"
      doneLabel="Show members"
    >
      <p>Fields</p>
    </PhoneListBar>
  );
}

describe("PhoneListBar", () => {
  it("counts the active filters on the Filter button", () => {
    renderPage(<Harness />);
    expect(screen.getByRole("button", { name: "Filter (2)" })).toBeInTheDocument();
  });

  it("opens the sheet and closes it with the done button", async () => {
    const { user } = renderPage(<Harness />);
    await user.click(screen.getByRole("button", { name: "Filter (2)" }));
    expect(await screen.findByRole("dialog", { name: "Filter members" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show members" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("moves focus to the Filter button when the last chip goes", async () => {
    const { user } = renderPage(<Harness />);
    await user.click(screen.getByRole("button", { name: "Remove filter: Status" }));
    await user.click(screen.getByRole("button", { name: "Remove filter: Role" }));
    expect(screen.getByRole("button", { name: "Filter" })).toHaveFocus();
  });
});

describe("PhoneListBar's open state", () => {
  it("ignores open when onOpenChange isn't given", () => {
    renderPage(
      // @ts-expect-error open and onOpenChange come as a pair
      <PhoneListBar search={<input aria-label="Search" />} chips={[]} onRemove={() => {}} onClearAll={() => {}} title="Filter x" doneLabel="Show x" open>
        <p>Fields</p>
      </PhoneListBar>,
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("is controlled when both are given", () => {
    renderPage(
      <PhoneListBar search={<input aria-label="Search" />} chips={[]} onRemove={() => {}} onClearAll={() => {}} title="Filter x" doneLabel="Show x" open onOpenChange={() => {}}>
        <p>Fields</p>
      </PhoneListBar>,
    );
    expect(screen.getByRole("dialog", { name: "Filter x" })).toBeInTheDocument();
  });
});
