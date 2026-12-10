import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";
import { routes as appRoutes } from "@/router";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { Block, Section, SectionSummary } from "./guide-api";

const t = (text: string, extra: object = {}) => ({ text, ...extra });

const SUMMARIES: SectionSummary[] = [
  { anchor: "using-calls", title: "Calls", manual: "using", path: ["Using Keevah day to day"] },
  { anchor: "using-messages", title: "Messages", manual: "using", path: ["Using Keevah day to day"] },
  { anchor: "admin-staff", title: "Staff and roles", manual: "admin", path: ["Administration and settings", "People"] },
  { anchor: "admin-cafe", title: "Café hours", manual: "admin", path: ["Administration and settings"] },
];

const BLOCKS: Block[] = [
  { type: "heading", level: 4, text: "A small heading" },
  { type: "paragraph", inlines: [t("Plain "), t("strong", { bold: true }), t(" and "), t("mono", { code: true })] },
  { type: "list", ordered: true, depth: 0, items: [[t("First")], [t("Second")]], start: 1 },
  { type: "list", ordered: false, depth: 1, items: [[t("Nested bullet")]], start: null },
  { type: "list", ordered: true, depth: 0, items: [[t("Third")]], start: 3 },
  {
    type: "table",
    header: [[t("Name")], [t("Does")]],
    rows: [[[t("Alpha")], [t("Something very long ".repeat(30))]]],
  },
  { type: "code", text: "line one\n  line two" },
  {
    type: "paragraph",
    inlines: [
      t("local", { href: "/settings/staff" }),
      t(" "),
      t("outside", { href: "https://example.com/x" }),
      t(" "),
      t("evil", { href: "javascript:alert(1)" }),
      t(" "),
      t("<img src=x onerror=alert(1)>"),
    ],
  },
];

const detail = (anchor: string): Section => {
  const s = SUMMARIES.find((x) => x.anchor === anchor)!;
  return { ...s, blocks: BLOCKS };
};

function mock() {
  server.use(
    http.get("/api/guide/sections", () => HttpResponse.json([...SUMMARIES.slice(2), ...SUMMARIES.slice(0, 2)])),
    http.get("/api/guide/sections/:anchor", ({ params }) => {
      const s = SUMMARIES.find((x) => x.anchor === params.anchor);
      return s ? HttpResponse.json(detail(s.anchor)) : HttpResponse.json({ detail: "Not found" }, { status: 404 });
    }),
    http.get("/api/live-calls", () => HttpResponse.json([])),
  );
}

afterEach(resetWidth);

const open = (path: string, me = makeMe("staff")) => renderRoutes(appRoutes, { me, path });

describe("the manuals' index", () => {
  it("lists both manuals with their sections and the path as a trail", async () => {
    mock();
    open("/about/guide");
    expect(await screen.findByRole("heading", { level: 1, name: "Manuals" })).toBeInTheDocument();
    const using = within(await screen.findByRole("region", { name: "Using Keevah day to day" }));
    expect(using.getByRole("link", { name: /Calls/ })).toHaveAttribute("href", "/about/guide/using-calls");
    const admin = within(screen.getByRole("region", { name: "Administration and settings" }));
    expect(admin.getByRole("link", { name: /Staff and roles/ })).toHaveAttribute("href", "/about/guide/admin-staff");
    expect(admin.getByText("Administration and settings › People")).toBeInTheDocument();
  });

  it("filters by title and path, ignoring case and accents", async () => {
    mock();
    open("/about/guide");
    await screen.findByRole("link", { name: /Calls/ });
    await userEvent.type(screen.getByRole("searchbox", { name: "Find a section" }), "CAFE");
    expect(screen.getByRole("link", { name: /Café hours/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Calls/ })).toBeNull();
    await userEvent.clear(screen.getByRole("searchbox"));
    await userEvent.type(screen.getByRole("searchbox"), "people");
    expect(screen.getByRole("link", { name: /Staff and roles/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Messages/ })).toBeNull();
    expect(screen.getByText("1 of 4 sections")).toBeInTheDocument();
    await userEvent.type(screen.getByRole("searchbox"), "zzzz");
    expect(screen.getByText("No section matches")).toBeInTheDocument();
  });

  it("is closed to a role without About Keevah", async () => {
    mock();
    open("/about/guide", withCaps(makeMe("staff"), { remove: ["guide.view", "guide.ask"] }));
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });
});

describe("a manual section", () => {
  it("renders its blocks as elements", async () => {
    mock();
    open("/about/guide/using-calls");
    expect(await screen.findByRole("heading", { level: 1, name: "Calls" })).toBeInTheDocument();
    expect(document.title).toBe("Calls · Keevah");
    expect(screen.getByRole("heading", { level: 3, name: "A small heading" })).toBeInTheDocument();
    expect(screen.getByText("strong").tagName).toBe("STRONG");
    expect(screen.getByText("mono").tagName).toBe("CODE");
    const ols = screen.getAllByRole("list").filter((l) => l.tagName === "OL" && !l.closest("nav"));
    expect(ols[0]).toHaveAttribute("start", "1");
    expect(ols[1]).toHaveAttribute("start", "3");
    const nested = screen.getByText("Nested bullet").closest("ul")!;
    expect(nested.className).toContain("ms-6");
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Name" })).toBeInTheDocument();
    const pre = screen.getByText(/line one/).closest("pre")!;
    expect(pre.textContent).toBe("line one\n  line two");
  });

  it("links a page of the dashboard, an https address in a new tab, and prints anything else as text", async () => {
    mock();
    open("/about/guide/using-calls");
    const local = await screen.findByRole("link", { name: "local" });
    expect(local).toHaveAttribute("href", "/settings/staff");
    expect(local).not.toHaveAttribute("target");
    const out = screen.getByRole("link", { name: "outside" });
    expect(out).toHaveAttribute("href", "https://example.com/x");
    expect(out).toHaveAttribute("target", "_blank");
    expect(out).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: "evil" })).toBeNull();
    expect(screen.getByText(/evil/)).toBeInTheDocument();
    expect(screen.getByText("<img src=x onerror=alert(1)>", { exact: false })).toBeInTheDocument();
    expect(document.querySelector("article img")).toBeNull();
  });

  it("follows a local link inside the dashboard", async () => {
    mock();
    open("/about/guide/using-calls", makeMe("owner"));
    await userEvent.click(await screen.findByRole("link", { name: "local" }));
    await waitFor(() => expect(screen.queryByRole("heading", { level: 1, name: "Calls" })).toBeNull());
  });

  it("has a breadcrumb, a back link and previous and next sections in manual order", async () => {
    mock();
    open("/about/guide/using-messages");
    await screen.findByRole("heading", { level: 1, name: "Messages" });
    const crumbs = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
    expect(crumbs.getByRole("link", { name: "About Keevah" })).toHaveAttribute("href", "/about");
    expect(crumbs.getByRole("link", { name: "Manuals" })).toHaveAttribute("href", "/about/guide");
    expect(crumbs.getByText("Messages")).toHaveAttribute("aria-current", "page");
    const pager = within(screen.getByRole("navigation", { name: "Other sections" }));
    expect(pager.getByRole("link", { name: /Previous: Calls/ })).toHaveAttribute("href", "/about/guide/using-calls");
    expect(pager.getByRole("link", { name: /Next: Staff and roles/ })).toHaveAttribute("href", "/about/guide/admin-staff");
    expect(screen.getByRole("link", { name: /Back to the manuals/ })).toHaveAttribute("href", "/about/guide");
  });

  it("has no Previous on the first section", async () => {
    mock();
    open("/about/guide/using-calls");
    await screen.findByRole("heading", { level: 1, name: "Calls" });
    expect(screen.queryByRole("link", { name: /Previous:/ })).toBeNull();
    expect(await screen.findByRole("link", { name: /Next: Messages/ })).toBeInTheDocument();
  });

  it("says plainly when the section is unknown", async () => {
    mock();
    open("/about/guide/nope");
    expect(await screen.findByText("That section isn't in the manuals")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to the manuals/ })).toHaveAttribute("href", "/about/guide");
  });

  it("is closed to a role without About Keevah", async () => {
    mock();
    open("/about/guide/using-calls", withCaps(makeMe("staff"), { remove: ["guide.view", "guide.ask"] }));
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1, name: "Calls" })).toBeNull();
  });

  it("follows the index order though the server lists the administration manual first", async () => {
    mock();
    open("/about/guide/admin-cafe");
    await screen.findByRole("heading", { level: 1, name: "Café hours" });
    expect(screen.getByRole("link", { name: /Previous: Staff and roles/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Next:/ })).toBeNull();
  });

  it("crosses from the first manual to the second", async () => {
    mock();
    open("/about/guide/using-messages");
    expect(await screen.findByRole("link", { name: /Next: Staff and roles/ })).toBeInTheDocument();
  });

  it.each([
    "/\t/evil.com",
    "/ x",
    "https://a.com@evil.com",
    "https://evil.com\\x",
    "//evil.com",
    "/\\evil.com",
    "javascript:alert(1)",
    "data:text/html,x",
    "http://example.com",
    "mailto:a@b.com",
  ])("prints %j as text, not a link", async (href) => {
    mock();
    server.use(
      http.get("/api/guide/sections/using-calls", () =>
        HttpResponse.json({ ...detail("using-calls"), blocks: [{ type: "paragraph", inlines: [t("bad link", { href })] }] }),
      ),
    );
    open("/about/guide/using-calls");
    await screen.findByText("bad link");
    expect(screen.queryByRole("link", { name: "bad link" })).toBeNull();
  });

  it("wraps a 300-character unbroken string on a phone", async () => {
    setWidth(390);
    mock();
    const long = "x".repeat(300);
    server.use(
      http.get("/api/guide/sections/using-calls", () =>
        HttpResponse.json({
          ...detail("using-calls"),
          blocks: [
            { type: "heading", level: 4, text: long },
            { type: "paragraph", inlines: [t(long)] },
            { type: "list", ordered: false, depth: 0, items: [[t(long)]], start: null },
            { type: "table", header: [[t("A")]], rows: [[[t(long)]]] },
          ],
        }),
      ),
    );
    open("/about/guide/using-calls");
    await screen.findByRole("heading", { level: 1, name: "Calls" });
    expect(screen.getByRole("heading", { level: 3 }).className).toContain("break-words");
    const wrapped = screen.getAllByText(long).map((el) => el.closest("h3, p, ul, td")!.className);
    expect(wrapped).toHaveLength(4);
    for (const c of wrapped) expect(c).toContain("break-words");
    expect(screen.getByRole("table").parentElement!.className).toContain("overflow-x-auto");
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(390);
  });

  it("names a table by its number and the heading it comes under", async () => {
    mock();
    open("/about/guide/using-calls");
    expect(await screen.findByRole("region", { name: "Table 1: A small heading" })).toBeInTheDocument();
  });

  it("offers to retry when the other sections can't be loaded", async () => {
    mock();
    server.use(http.get("/api/guide/sections", () => HttpResponse.json({ detail: "boom" }, { status: 500 })));
    open("/about/guide/using-calls");
    await screen.findByRole("heading", { level: 1, name: "Calls" });
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("gives the not-found page a heading", async () => {
    mock();
    open("/about/guide/nope");
    expect(await screen.findByRole("heading", { level: 1, name: "That section isn't in the manuals" })).toBeInTheDocument();
  });

  it("fits a 390 px phone, a wide table scrolling inside its own wrapper", async () => {
    setWidth(390);
    mock();
    open("/about/guide/using-calls");
    await screen.findByRole("heading", { level: 1, name: "Calls" });
    const wrapper = screen.getByRole("table").parentElement!;
    expect(wrapper.className).toContain("overflow-x-auto");
    const pre = screen.getByText(/line one/).closest("pre")!;
    expect(pre.className).toContain("overflow-x-auto");
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(390);
  });
});
