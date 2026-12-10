import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen, within } from "@testing-library/react";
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

function renderGuide(me: Me = makeMe("owner"), onAsk?: () => void) {
  return renderPage(<GuidePage onAsk={onAsk} />, { path: "/about", me });
}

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
    expect(steps.getByText("Four steps to a receptionist that works.")).toBeInTheDocument();
    expect(steps.queryByText(/left out/)).toBeNull();
    const cards = within(screen.getByRole("region", { name: "What you can do with Keevah" }));
    expect(cards.getAllByRole("heading", { level: 3 })).toHaveLength(9);
    expect(cards.getByRole("link", { name: "Open Branding" })).toHaveAttribute("href", "/settings/branding");
  });

  it("leaves out the steps and cards a member can't open, and says so", () => {
    renderGuide(makeMe("staff"));
    const steps = within(screen.getByRole("region", { name: "Start here" }));
    expect(steps.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Make a test call"]);
    expect(steps.getByText("One step to a receptionist that works.")).toBeInTheDocument();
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

  it("drops a section whose every item is hidden, and its jump link with it", () => {
    renderGuide(guideOnly());
    expect(screen.queryByRole("region", { name: "Start here" })).toBeNull();
    expect(screen.queryByRole("region", { name: "What you can do with Keevah" })).toBeNull();
    expect(screen.getByRole("region", { name: "What's new" })).toBeInTheDocument();
    expect(within(jumpBar()).getAllByRole("link").map((a) => a.textContent)).toEqual(["What's new", "Manuals"]);
  });

  it("links to the manuals from the jump bar and the header", () => {
    renderGuide();
    expect(within(jumpBar()).getByRole("link", { name: "Manuals" })).toHaveAttribute("href", "/about/guide");
    expect(screen.getByRole("link", { name: "Read the manuals" })).toHaveAttribute("href", "/about/guide");
  });

  it("shows Ask for help only with guide.ask", () => {
    renderGuide(withCaps(makeMe("owner"), { remove: ["guide.ask"] }));
    expect(screen.queryByRole("button", { name: "Ask for help" })).toBeNull();
  });

  it("calls onAsk from Ask for help", async () => {
    const onAsk = vi.fn();
    const { user } = renderGuide(makeMe("staff"), onAsk);
    await user.click(screen.getByRole("button", { name: "Ask for help" }));
    expect(onAsk).toHaveBeenCalledTimes(1);
  });

  it("does nothing, and doesn't break, when Ask for help has nothing to open yet", async () => {
    const { user } = renderGuide(makeMe("staff"));
    await user.click(screen.getByRole("button", { name: "Ask for help" }));
    expect(screen.getByRole("heading", { level: 1, name: "About Keevah" })).toBeInTheDocument();
  });

  it("jumps with real anchor links that move focus to the section", async () => {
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
      expect(document.activeElement).toBe(document.getElementById(id));
      expect(document.activeElement?.tagName).toBe("SECTION");
    }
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
