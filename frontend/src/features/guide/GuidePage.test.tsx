import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { routes as appRoutes } from "@/router";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderPage, renderRoutes } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { Me } from "@/types/api";
import { GuidePage } from "./GuidePage";

const VERSION = JSON.parse(readFileSync(resolve(__dirname, "../../../package.json"), "utf8")).version as string;

/** Someone who may open the page and nothing else. */
const guideOnly = (): Me => {
  const me = makeMe("staff");
  return { ...me, active: { ...me.active!, capabilities: ["guide.view"] } };
};

function renderGuide(me: Me = makeMe("owner"), path = "/about") {
  return renderPage(<GuidePage />, { path, me });
}

const LEAD = "The first things to do with Keevah.";

const jumpBar = () => screen.getByRole("navigation", { name: "On this page" });

describe("the About Keevah route", () => {
  it("opens for anyone with About Keevah", async () => {
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: makeMe("staff"), path: "/about" });
    expect(await screen.findByRole("heading", { level: 1, name: "About Keevah" })).toBeInTheDocument();
    expect(document.title).toBe("About Keevah · Keevah");
  });

  it("is closed to a role without it", async () => {
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: withCaps(makeMe("staff"), { remove: ["guide.view", "guide.ask"] }), path: "/about" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1, name: "About Keevah" })).toBeNull();
  });
});

describe("GuidePage", () => {
  it("shows the header, the version this dashboard was built as, and the sections in order", () => {
    renderGuide();
    expect(screen.getByRole("heading", { level: 1, name: "About Keevah" })).toBeInTheDocument();
    expect(screen.getByText(/answers your organisation's phone as an AI receptionist/)).toBeInTheDocument();
    expect(VERSION).toMatch(/^\d+\.\d+\.\d+$/);
    expect(screen.getByText(`Version ${VERSION}`)).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Start here",
      "What you can do with Keevah",
      "What's new",
    ]);
  });

  it("gives an owner all four steps and all nine cards, each linking to its page", () => {
    renderGuide();
    const steps = within(screen.getByRole("region", { name: "Start here" }));
    expect(steps.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Set up your line",
      "Add your people",
      "Teach it your business",
      "Make a test call",
    ]);
    expect(steps.getByRole("link", { name: "Open Setup" })).toHaveAttribute("href", "/settings/setup");
    expect(steps.getByText(LEAD)).toBeInTheDocument();
    expect(steps.queryByText(/left out/)).toBeNull();
    const cards = within(screen.getByRole("region", { name: "What you can do with Keevah" }));
    expect(cards.getAllByRole("heading", { level: 3 })).toHaveLength(9);
    expect(cards.getByRole("link", { name: "Open Branding" })).toHaveAttribute("href", "/settings/branding");
  });

  it("leaves out the steps and cards a member can't open, and says so", () => {
    renderGuide(makeMe("staff"));
    const steps = within(screen.getByRole("region", { name: "Start here" }));
    expect(steps.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Make a test call"]);
    expect(steps.getByText(LEAD)).toBeInTheDocument();
    expect(steps.getByText("Steps you don't have access to are left out, so this list matches your role.")).toBeInTheDocument();
    const cards = within(screen.getByRole("region", { name: "What you can do with Keevah" }));
    expect(cards.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Live calls",
      "Call logs and summaries",
      "Messages to return",
    ]);
    expect(screen.queryByRole("link", { name: "Open Branding" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Open Setup" })).toBeNull();
  });

  it("words the steps' line for any number of steps (one, two or four)", () => {
    const two = { ...guideOnly(), active: { ...guideOnly().active!, capabilities: ["guide.view", "calls.view", "knowledge.view"] } } as Me;
    for (const [me, count] of [[makeMe("staff"), 1], [two, 2], [makeMe("owner"), 4]] as const) {
      const { unmount } = renderGuide(me);
      const steps = within(screen.getByRole("region", { name: "Start here" }));
      expect(steps.getAllByRole("heading", { level: 3 })).toHaveLength(count);
      expect(steps.getByText(LEAD)).toBeInTheDocument();
      expect(steps.queryByText(/\b(one|two|three|four|\d+) steps?\b/i)).toBeNull();
      unmount();
    }
  });

  it("drops a section whose every item is hidden, and its jump link with it", () => {
    renderGuide(guideOnly());
    expect(screen.queryByRole("region", { name: "Start here" })).toBeNull();
    expect(screen.queryByRole("region", { name: "What you can do with Keevah" })).toBeNull();
    expect(screen.getByRole("region", { name: "What's new" })).toBeInTheDocument();
    expect(within(jumpBar()).getAllByRole("link").map((a) => a.textContent)).toEqual(["What's new", "Manuals"]);
  });

  it("links to the manuals from the header, and from the jump bar from 640 px up (phones keep the header's)", () => {
    renderGuide();
    const manuals = within(jumpBar()).getByRole("link", { name: "Manuals" });
    expect(manuals).toHaveAttribute("href", "/about/guide");
    expect(manuals).toHaveClass("hidden", "sm:inline-flex");
    expect(screen.getByRole("link", { name: "Read the manuals" })).toHaveAttribute("href", "/about/guide");
  });

  it("colours its page links like the rest of the dashboard's links, so an organisation's Brand colour applies", () => {
    renderGuide();
    for (const name of ["Open Setup", "Open Branding"]) {
      const link = screen.getByRole("link", { name });
      expect(link).toHaveClass("text-primary");
      expect(link.className).not.toMatch(/tone-/);
    }
  });

  it("shows Ask for help only with guide.ask", () => {
    renderGuide(withCaps(makeMe("owner"), { remove: ["guide.ask"] }));
    expect(screen.queryByRole("button", { name: "Ask for help" })).toBeNull();
  });

  it("opens Ask for help as a dialog, and says whether it's open (AskPanel.test.tsx has the panel)", async () => {
    const { user } = renderGuide(makeMe("staff"));
    const ask = screen.getByRole("button", { name: "Ask for help" });
    expect(ask).toHaveAttribute("aria-haspopup", "dialog");
    expect(ask).toHaveAttribute("aria-expanded", "false");
    await user.click(ask);
    expect(ask).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByRole("dialog", { name: "Ask for help" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(ask).toHaveAttribute("aria-expanded", "false"));
  });

  it("jumps with real anchor links that move focus to the section's heading", async () => {
    const { user } = renderGuide();
    const links = within(jumpBar()).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Start here", "#start-here"],
      ["What you can do", "#what-you-can-do"],
      ["What's new", "#whats-new"],
      ["Manuals", "/about/guide"],
    ]);
    for (const [name, id] of [["What you can do", "what-you-can-do"], ["What's new", "whats-new"], ["Start here", "start-here"]] as const) {
      await user.click(within(jumpBar()).getByRole("link", { name }));
      const heading = document.getElementById(id)!;
      expect(document.activeElement).toBe(heading);
      expect(heading.tagName).toBe("H2");
      expect(heading).toHaveAttribute("tabindex", "-1");
      expect(heading.closest("section")).toHaveAttribute("aria-labelledby", id);
    }
  });

  it("opens at the section a link names (/about#whats-new), after a reload or from a shared link", async () => {
    const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
    renderGuide(makeMe("owner"), "/about#whats-new");
    const heading = screen.getByRole("heading", { level: 2, name: "What's new" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(scrolled.mock.contexts).toContain(heading);
  });

  it("links Updates from What's new for a super admin only", () => {
    renderGuide(makeMe("super_admin"));
    expect(screen.getByRole("link", { name: /Updates/ })).toHaveAttribute("href", "/system");
  });

  it("gives every card its icon, on a tile in the badges' tone pairs (t1-t4: info, success, violet, warning)", () => {
    renderGuide();
    const tiles = [...screen.getByRole("region", { name: "What you can do with Keevah" }).querySelectorAll("[data-tile]")];
    expect(tiles).toHaveLength(9);
    for (const tile of tiles) expect(tile.querySelector("svg"), tile.closest("li")?.textContent ?? "").not.toBeNull();
    const tones = tiles.map((t) => /bg-tone-([a-z]+)-bg/.exec(t.className)?.[1]);
    expect(tones).toEqual(["info", "info", "success", "success", "violet", "violet", "warning", "warning", "info"]);
  });
});

describe("GuidePage: the jump bar's marker", () => {
  const own = {
    scrollY: Object.getOwnPropertyDescriptor(window, "scrollY"),
    innerHeight: Object.getOwnPropertyDescriptor(window, "innerHeight"),
  };
  afterEach(() => {
    for (const [key, descriptor] of Object.entries(own)) {
      if (descriptor) Object.defineProperty(window, key, descriptor);
      else delete (window as unknown as Record<string, unknown>)[key];
    }
    delete (document.documentElement as unknown as Record<string, unknown>).scrollHeight;
  });

  /** Where each section's heading is on screen, how far the page is scrolled and how tall it all is. */
  function place(tops: Record<string, number>, { scrollY = 0, innerHeight = 900, scrollHeight = 3000 } = {}) {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      const top = tops[this.id] ?? 0;
      return { top, bottom: top + 30, left: 0, right: 0, width: 0, height: 30, x: 0, y: top, toJSON: () => ({}) } as DOMRect;
    });
    Object.defineProperty(window, "scrollY", { configurable: true, value: scrollY });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: innerHeight });
    Object.defineProperty(document.documentElement, "scrollHeight", { configurable: true, value: scrollHeight });
  }
  const marked = () => within(jumpBar()).getAllByRole("link").filter((a) => a.getAttribute("aria-current") === "location").map((a) => a.textContent);

  it("marks where the page opens, without waiting for a scroll", async () => {
    place({ "start-here": -500, "what-you-can-do": 100, "whats-new": 700 }, { scrollY: 600 });
    renderGuide();
    await waitFor(() => expect(marked()).toEqual(["What you can do"]));
  });

  it("marks the last section once the page can't scroll any further, though its top never reaches the line", async () => {
    place({ "start-here": 200, "what-you-can-do": 700, "whats-new": 1400 });
    renderGuide();
    await waitFor(() => expect(marked()).toEqual(["Start here"]));
    place({ "start-here": -900, "what-you-can-do": -400, "whats-new": 500 }, { scrollY: 1000, innerHeight: 900, scrollHeight: 1900 });
    fireEvent.scroll(window);
    await waitFor(() => expect(marked()).toEqual(["What's new"]));
  });

  it("keeps the section a jump link chose while its heading is on screen, then follows the scrolling again", async () => {
    place({ "start-here": 200, "what-you-can-do": 700, "whats-new": 1400 });
    const { user } = renderGuide();
    await user.click(within(jumpBar()).getByRole("link", { name: "What you can do" }));
    // A tall window: the page ends before the section reaches the top, and What's new is on screen too.
    place({ "start-here": -300, "what-you-can-do": 128, "whats-new": 900 }, { scrollY: 500, innerHeight: 1400, scrollHeight: 1900 });
    fireEvent.scroll(window);
    await new Promise((r) => setTimeout(r, 50));
    expect(marked()).toEqual(["What you can do"]);
    place({ "start-here": -600, "what-you-can-do": -200, "whats-new": 300 }, { scrollY: 800, innerHeight: 900, scrollHeight: 3000 });
    fireEvent.scroll(window);
    await waitFor(() => expect(marked()).toEqual(["What's new"]));
  });
});

describe("GuidePage on a phone (390 px)", () => {
  afterEach(resetWidth);

  it("keeps everything inside the screen: one column, a jump bar that scrolls on its own, and words that wrap", () => {
    setWidth(390);
    renderGuide();
    const bar = jumpBar();
    expect(bar).toHaveClass("overflow-x-auto");
    expect(bar.closest("[data-guide-page]")).toHaveClass("min-w-0");
    for (const name of ["Start here", "What you can do with Keevah"]) {
      const list = within(screen.getByRole("region", { name })).getByRole("list");
      expect(list).toHaveClass("grid-cols-1");
      expect(list.className).not.toMatch(/(^|\s)grid-cols-[2-9]/);
    }
    // Nothing wider than the screen: no fixed width of 100 px or more anywhere on the page.
    for (const el of document.querySelectorAll("[data-guide-page] *")) {
      expect(el.getAttribute("class") ?? "", el.tagName).not.toMatch(/(^|\s)(w|min-w|basis)-\[\d{3,}(px)?\]/);
    }
  });

  it("makes every link and button a 44 px target", () => {
    setWidth(390);
    renderGuide(makeMe("super_admin"));
    const targets = [...screen.getAllByRole("link"), ...screen.getAllByRole("button")];
    expect(targets.length).toBeGreaterThan(15);
    for (const el of targets) expect(el, el.textContent ?? "").toHaveClass("min-h-11");
  });
});

it("colours the guide only with theme tokens, so themes, dark mode and High Contrast apply", () => {
  const files = readdirSync(__dirname).filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.endsWith(".d.ts"));
  expect(files).toEqual(expect.arrayContaining(["GuidePage.tsx", "WhatsNew.tsx", "guide-api.ts"]));
  for (const file of files) {
    expect(readFileSync(resolve(__dirname, file), "utf8"), file).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|oklch\(|\b(bg|text|border)-(white|black|gray|slate|zinc|neutral|stone|red|green|blue|yellow|amber|emerald|sky|violet)\b/);
  }
});
