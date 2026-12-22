import { describe, expect, it, vi } from "vitest";
import { contextLine } from "./api";
import { pressOnTopCall, shortcutFor, typingOrBusy } from "./shortcuts";

const key = (k: string, extra: Partial<KeyboardEvent> = {}) => ({
  key: k, ctrlKey: false, metaKey: false, altKey: false, repeat: false, ...extra,
});

describe("shortcutFor", () => {
  it("knows T, F and ? in either case", () => {
    expect(shortcutFor(key("t"))?.action).toBe("take");
    expect(shortcutFor(key("T"))?.action).toBe("take");
    expect(shortcutFor(key("f"))?.action).toBe("fallback");
    expect(shortcutFor(key("?"))?.action).toBeNull();
  });

  it("ignores other keys, held modifiers and a key held down", () => {
    expect(shortcutFor(key("x"))).toBeNull();
    expect(shortcutFor(key("t", { ctrlKey: true }))).toBeNull();
    expect(shortcutFor(key("f", { metaKey: true }))).toBeNull();
    expect(shortcutFor(key("t", { altKey: true }))).toBeNull();
    expect(shortcutFor(key("t", { repeat: true }))).toBeNull();
  });
});

describe("typingOrBusy", () => {
  it("is true in a field and while a dialog is open", () => {
    document.body.innerHTML = `<input id="a"><div id="b"></div>`;
    expect(typingOrBusy(document.getElementById("a"))).toBe(true);
    expect(typingOrBusy(document.getElementById("b"))).toBe(false);
    document.body.insertAdjacentHTML("beforeend", `<div role="alertdialog"></div>`);
    expect(typingOrBusy(document.getElementById("b"))).toBe(true);
    document.body.innerHTML = "";
  });
});

describe("pressOnTopCall", () => {
  it("presses the button on the first call only", () => {
    document.body.innerHTML = `
      <div data-call="1"><button data-action="take" disabled>Take</button></div>
      <div data-call="2"><button data-action="take">Take</button></div>`;
    const second = document.querySelector<HTMLButtonElement>('[data-call="2"] button')!;
    const clicked = vi.fn();
    second.addEventListener("click", clicked);
    expect(pressOnTopCall("take")).toBe(false); // the top call can't be taken: never the one below
    expect(clicked).not.toHaveBeenCalled();
    document.body.innerHTML = `<div data-call="1"><button data-action="take">Take</button></div>`;
    const top = document.querySelector<HTMLButtonElement>("button")!;
    const pressed = vi.fn();
    top.addEventListener("click", pressed);
    expect(pressOnTopCall("take")).toBe(true);
    expect(pressed).toHaveBeenCalledOnce();
    document.body.innerHTML = "";
  });

  it("does nothing when no call is listed", () => {
    document.body.innerHTML = "";
    expect(pressOnTopCall("take")).toBe(false);
  });
});

describe("contextLine", () => {
  it("says nothing for a stranger", () => {
    expect(contextLine(undefined)).toBeNull();
    expect(contextLine({ contact_name: null, contact_company: null, calls_this_week: 0, open_messages: 0 })).toBeNull();
    expect(contextLine({ contact_name: null, contact_company: null, calls_this_week: null, open_messages: null })).toBeNull();
  });

  it("uses the singular for one", () => {
    expect(contextLine({ contact_name: null, contact_company: null, calls_this_week: 1, open_messages: 1 })).toBe(
      "Called once this week · 1 message not returned",
    );
  });

  it("lists what is known", () => {
    expect(contextLine({ contact_name: "Sam", contact_company: null, calls_this_week: 4, open_messages: 2 })).toBe(
      "Saved as Sam · Called 4 times this week · 2 messages not returned",
    );
  });
});
