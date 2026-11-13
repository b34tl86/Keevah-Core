import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InfoTip } from "./InfoTip";

/** Pretend the pointer is a mouse (hover works) or a finger (it doesn't). */
function pointer(mouse: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: mouse && query.includes("hover: hover"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    onchange: null,
    dispatchEvent: () => false,
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("InfoTip", () => {
  it("opens on click and closes on Escape, returning focus", async () => {
    const user = userEvent.setup();
    render(<InfoTip label="Fallback extension">Used when the AI is unavailable.</InfoTip>);
    const button = screen.getByRole("button", { name: "More about Fallback extension" });
    await user.click(button);
    expect(screen.getByRole("dialog")).toHaveTextContent("Used when the AI is unavailable.");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("opens from the keyboard", async () => {
    const user = userEvent.setup();
    render(<InfoTip label="Fallback extension">Used when the AI is unavailable.</InfoTip>);
    await user.tab();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("keeps the text as an accessible description while closed", () => {
    render(
      <>
        <input aria-label="Ext" aria-describedby="x" />
        <InfoTip label="Ext" id="x">
          Used when the AI is unavailable.
        </InfoTip>
      </>,
    );
    expect(screen.getByRole("textbox")).toHaveAccessibleDescription("Used when the AI is unavailable.");
  });

  it("does not open on hover for touch", async () => {
    pointer(false);
    const user = userEvent.setup();
    render(<InfoTip label="Ext">Used when the AI is unavailable.</InfoTip>);
    await user.hover(screen.getByRole("button", { name: "More about Ext" }));
    await act(() => new Promise((resolve) => setTimeout(resolve, 400)));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens on hover after 300ms for a mouse", async () => {
    pointer(true);
    vi.useFakeTimers();
    render(<InfoTip label="Ext">Used when the AI is unavailable.</InfoTip>);
    // React reads pointer enter from pointerover.
    fireEvent.pointerOver(screen.getByRole("button", { name: "More about Ext" }));
    await act(() => vi.advanceTimersByTimeAsync(299));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("InfoTip: hover with a mouse", () => {
  it("opening on hover leaves focus in the field being typed in", async () => {
    pointer(true);
    vi.useFakeTimers();
    render(
      <>
        <input aria-label="Receptionist name" />
        <InfoTip label="Receptionist name">It introduces itself with this name.</InfoTip>
      </>,
    );
    const field = screen.getByRole("textbox");
    field.focus();
    fireEvent.pointerOver(screen.getByRole("button", { name: "More about Receptionist name" }));
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(field).toHaveFocus();
  });

  it("closing after a hover also leaves focus in the field", async () => {
    pointer(true);
    vi.useFakeTimers();
    render(
      <>
        <input aria-label="Receptionist name" />
        <InfoTip label="Receptionist name">It introduces itself with this name.</InfoTip>
      </>,
    );
    const field = screen.getByRole("textbox");
    field.focus();
    const button = screen.getByRole("button", { name: "More about Receptionist name" });
    fireEvent.pointerOver(button);
    await act(() => vi.advanceTimersByTimeAsync(300));
    fireEvent.pointerOut(button);
    await act(() => vi.advanceTimersByTimeAsync(150));
    // Radix hands focus back on a timer of its own, just after the close.
    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(field).toHaveFocus();
  });

  it("a click after a hover keeps it open", async () => {
    pointer(true);
    vi.useFakeTimers();
    render(<InfoTip label="Ext">Used when the AI is unavailable.</InfoTip>);
    const button = screen.getByRole("button", { name: "More about Ext" });
    fireEvent.pointerOver(button);
    await act(() => vi.advanceTimersByTimeAsync(300));
    fireEvent.click(button);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
