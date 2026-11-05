import { screen, within } from "@testing-library/react";
import { useState } from "react";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { SETTINGS } from "./index";
import { searchSettings, settingHref } from "./search";
import SearchDialog from "./SearchDialog";

function Harness() {
  const [open, setOpen] = useState(true);
  return open ? <SearchDialog onClose={() => setOpen(false)} /> : <p>Closed</p>;
}

function renderDialog({ me = makeMe("admin"), path = "/" }: { me?: Me; path?: string } = {}) {
  return renderRoutes([{ path: "*", element: <Harness /> }], { me, path });
}

const input = () => screen.getByRole("combobox", { name: "Search settings" });
const address = (router: ReturnType<typeof renderDialog>["router"]) => {
  const { pathname, search, hash } = router.state.location;
  return `${pathname}${search}${hash}`;
};

describe("SearchDialog", () => {
  it("lists matching settings with where each lives", async () => {
    const { user } = renderDialog();
    await user.type(input(), "ring");
    const option = screen.getByRole("option", { name: /Ring a person for/ });
    expect(within(option).getByText("Reception settings › Call handling")).toBeInTheDocument();
    expect(input()).toHaveAttribute("aria-expanded", "true");
    expect(input()).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
  });

  it("moves with the arrow keys, wraps, and opens with Enter", async () => {
    const { user, router } = renderDialog();
    const expected = searchSettings(SETTINGS, "email", "admin");
    expect(expected.length).toBeGreaterThan(2);
    await user.type(input(), "email");
    const options = screen.getAllByRole("option");
    expect(input()).toHaveAttribute("aria-activedescendant", options[0]!.id);
    expect(options[0]).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{ArrowUp}");
    expect(input()).toHaveAttribute("aria-activedescendant", options.at(-1)!.id);
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowUp}");
    expect(input()).toHaveAttribute("aria-activedescendant", options[1]!.id);

    await user.keyboard("{Enter}");
    expect(await screen.findByText("Closed")).toBeInTheDocument();
    expect(address(router)).toBe(settingHref(expected[1]!, null));
  });

  it("says how many it found, or that nothing matches", async () => {
    const { user } = renderDialog();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    await user.type(input(), "longest");
    expect(screen.getByRole("status")).toHaveTextContent("1 setting found");
    await user.clear(input());
    await user.type(input(), "xyzzy");
    expect(screen.getByRole("status")).toHaveTextContent("No settings match ‘xyzzy’");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(input()).toHaveAttribute("aria-expanded", "false");
    expect(input()).not.toHaveAttribute("aria-activedescendant");
  });

  it("keeps the organisation a super admin is looking at", async () => {
    const { user, router } = renderDialog({ me: makeMe("super_admin"), path: "/settings/knowledge?tenant_id=9" });
    await user.type(input(), "ring a person");
    await user.keyboard("{Enter}");
    expect(address(router)).toBe("/settings/reception?tenant_id=9#call-ring_seconds");
  });

  it("opens a result that is clicked", async () => {
    const { user, router } = renderDialog({ me: makeMe("viewer") });
    await user.type(input(), "two");
    await user.click(screen.getByRole("option", { name: /Two-step sign-in/ }));
    expect(address(router)).toBe("/account#two-step");
    expect(screen.getByText("Closed")).toBeInTheDocument();
  });

  it("starts from what was already typed", async () => {
    renderRoutes([{ path: "*", element: <SearchDialog onClose={() => {}} initialQuery="v" /> }], { me: makeMe("admin") });
    expect(input()).toHaveValue("v");
    expect(screen.getAllByRole("option").length).toBeGreaterThan(0);
  });
});
