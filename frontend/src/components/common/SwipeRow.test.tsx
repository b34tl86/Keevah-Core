import { fireEvent, screen, waitFor } from "@testing-library/react";
import { PhoneIcon, CheckIcon } from "lucide-react";
import { describe, expect, it } from "vitest";
import { renderPage } from "@/test/render";
import { SwipeRow, type RowAction } from "./SwipeRow";

const actions: RowAction[] = [
  { label: "Call back", icon: PhoneIcon, href: "tel:+971501234567" },
  { label: "Mark returned", icon: CheckIcon, onSelect: () => undefined },
];

function setup(list: RowAction[] = actions) {
  const utils = renderPage(
    <ul>
      <SwipeRow name="Ann" actions={list}>
        <a href="/somewhere">Ann row</a>
      </SwipeRow>
    </ul>,
  );
  return { ...utils, row: screen.getByRole("listitem") };
}

function drag(el: Element, dx: number, dy: number, pointerType = "touch") {
  const base = { pointerType, pointerId: 1, isPrimary: true };
  fireEvent.pointerDown(el, { ...base, clientX: 200, clientY: 100 });
  fireEvent.pointerMove(el, { ...base, clientX: 200 + dx / 2, clientY: 100 + dy / 2 });
  fireEvent.pointerMove(el, { ...base, clientX: 200 + dx, clientY: 100 + dy });
  fireEvent.pointerUp(el, { ...base, clientX: 200 + dx, clientY: 100 + dy });
}

describe("SwipeRow", () => {
  it("reveals the actions on a horizontal touch drag toward the inline end", () => {
    const { row } = setup();
    drag(row, -80, 4);
    expect(screen.getByRole("link", { name: "Call back" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mark returned" })).toBeInTheDocument();
  });

  it("closes on a drag back, on Escape and on a tap outside", async () => {
    const { row } = setup();
    const gone = () => waitFor(() => expect(screen.queryByRole("link", { name: "Call back" })).toBeNull());
    drag(row, -80, 0);
    drag(row, 80, 0);
    await gone();
    drag(row, -80, 0);
    fireEvent.keyDown(document, { key: "Escape" });
    await gone();
    drag(row, -80, 0);
    fireEvent.pointerDown(document.body, { pointerType: "touch", clientX: 5, clientY: 5 });
    await gone();
  });

  it("keeps the actions mounted through the slide back, so the strip is never blank", async () => {
    const { row } = setup();
    drag(row, -80, 0);
    drag(row, 80, 0);
    expect(screen.getByRole("link", { name: "Call back" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("link", { name: "Call back" })).toBeNull());
  });

  it("clips only while it is dragged, open or closing, so the focus ring shows at rest", async () => {
    const { row } = setup();
    expect(row).not.toHaveClass("overflow-hidden");
    drag(row, -80, 0);
    expect(row).toHaveClass("overflow-hidden");
    drag(row, 80, 0);
    await waitFor(() => expect(row).not.toHaveClass("overflow-hidden"));
  });

  it("ignores a mostly vertical drag and a mouse drag", () => {
    const { row } = setup();
    drag(row, -30, 80);
    expect(screen.queryByRole("link", { name: "Call back" })).toBeNull();
    drag(row, -80, 0, "mouse");
    expect(screen.queryByRole("link", { name: "Call back" })).toBeNull();
  });

  it("leaves a tap to the row's own link", () => {
    setup();
    drag(screen.getByRole("link", { name: "Ann row" }), -3, 0);
    expect(screen.queryByRole("link", { name: "Call back" })).toBeNull();
  });

  it("lists the actions in a menu button", async () => {
    const { user } = setup();
    await user.click(screen.getByRole("button", { name: "Actions for Ann" }));
    expect(await screen.findByRole("menuitem", { name: "Call back" })).toHaveAttribute("href", "tel:+971501234567");
    expect(screen.getByRole("menuitem", { name: "Mark returned" })).toBeInTheDocument();
  });

  it("has neither swipe nor menu without actions", () => {
    const { row } = setup([]);
    expect(screen.queryByRole("button", { name: "Actions for Ann" })).toBeNull();
    drag(row, -80, 0);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("mirrors the swipe under rtl", async () => {
    document.documentElement.dir = "rtl";
    try {
      const { row } = setup();
      drag(row, -80, 0);
      await waitFor(() => expect(screen.queryByRole("link", { name: "Call back" })).toBeNull());
      drag(row, 80, 0);
      expect(screen.getByRole("link", { name: "Call back" })).toBeInTheDocument();
    } finally {
      document.documentElement.removeAttribute("dir");
    }
  });
});
