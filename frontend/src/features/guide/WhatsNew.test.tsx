import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { makeMe, renderPage } from "@/test/render";
import type { Release } from "./whats-new";
import { preview } from "./release-text";
import { WhatsNew } from "./WhatsNew";

const release = (version: string, date: string, summary: string, groups: Release["groups"] = []): Release => ({ version, date, summary, groups });

const RELEASES: Release[] = [
  release("1.23.0", "2026-12-10", "Each organisation can have its own look.", [
    {
      label: "Added",
      items: [
        { title: "Themes, colours and fonts", text: "Six themes, your own accent and sidebar colours.", details: ["Keevah", "High Contrast"] },
        { title: null, text: "A plain bullet with no bold lead." },
      ],
    },
    { label: "Fixed", items: [{ title: "Reloading a page no longer signs you out later", text: "It used to, after about 30 seconds." }] },
  ]),
  release("1.22.2", "2026-12-08", "Give someone the staff list without PINs.", [{ label: "Added", items: [{ title: "Hidden", text: "Not on the page." }] }]),
  release("1.22.1", "2026-12-08", "A smaller fix.", [{ label: "Changed", items: [{ title: "Hidden too", text: "Not on the page." }] }]),
  release("1.22.0", "2026-12-07", "Phones get rows and a full-screen call."),
  release("1.21.0", "2026-12-07", "Upload departments, staff and members from a file."),
];

function renderNews(releases: readonly Release[] = RELEASES, updatesLink = false) {
  return renderPage(<WhatsNew releases={releases} updatesLink={updatesLink} />, { me: makeMe("owner") });
}

describe("WhatsNew", () => {
  it("shows the newest release in full: its groups, a bold lead when there is one, and the details as a nested list", () => {
    renderNews();
    const newest = screen.getByRole("article", { name: "Keevah 1.23.0" });
    const box = within(newest);
    expect(box.getByRole("heading", { level: 3, name: /1\.23\.0/ })).toBeInTheDocument();
    // A tone pill like every other badge: signage yellow only ever marks "you are here" (DESIGN.md).
    expect(box.getByText("Latest")).toHaveClass("bg-tone-info-bg", "text-tone-info-fg");
    expect(box.getByText("Latest").className).not.toMatch(/wayfinding/);
    expect(box.getByText("Each organisation can have its own look.")).toBeInTheDocument();
    expect(box.getByRole("heading", { level: 4, name: "Added" })).toBeInTheDocument();
    expect(box.getByRole("heading", { level: 4, name: "Fixed" })).toBeInTheDocument();
    // A plain small semibold label: the tracked uppercase Label style is for board heads, the sidebar and Settings.
    for (const h of box.getAllByRole("heading", { level: 4 })) {
      expect(h).toHaveClass("text-sm", "font-semibold");
      expect(h.className).not.toMatch(/uppercase|tracking/);
    }
    const lead = box.getByText("Themes, colours and fonts.");
    expect(lead.tagName).toBe("STRONG");
    expect(lead.closest("li")).toHaveTextContent("Themes, colours and fonts. Six themes, your own accent and sidebar colours.");
    const details = within(lead.closest("li")!).getByRole("list");
    expect(within(details).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Keevah", "High Contrast"]);
    const plain = box.getByText("A plain bullet with no bold lead.");
    expect(plain.closest("li")!.querySelector("strong")).toBeNull();
  });

  it("dates each release for the reader, with the date itself in a time element", () => {
    renderNews();
    const newest = screen.getByRole("article", { name: "Keevah 1.23.0" });
    const time = newest.querySelector("time")!;
    expect(time).toHaveAttribute("dateTime", "2026-12-10");
    expect(time).toHaveTextContent("10 Dec 2026");
  });

  it("shows only the summary for the next two, and marks only the newest as Latest", () => {
    renderNews();
    for (const version of ["1.22.2", "1.22.1"]) {
      const article = screen.getByRole("article", { name: `Keevah ${version}` });
      expect(within(article).queryByRole("list")).toBeNull();
      expect(within(article).queryByText("Latest")).toBeNull();
    }
    expect(screen.getByText("Give someone the staff list without PINs.")).toBeInTheDocument();
    expect(screen.queryByText("Not on the page.")).toBeNull();
    expect(screen.getAllByText("Latest")).toHaveLength(1);
  });

  it("keeps the older releases behind Older releases, which opens and closes them", async () => {
    const { user } = renderNews();
    expect(screen.queryByRole("article", { name: "Keevah 1.22.0" })).toBeNull();
    const toggle = screen.getByRole("button", { name: "Older releases" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("article", { name: "Keevah 1.22.0" })).toHaveTextContent("Phones get rows and a full-screen call.");
    expect(screen.getByRole("article", { name: "Keevah 1.21.0" })).toBeInTheDocument();
    expect(document.getElementById(toggle.getAttribute("aria-controls")!)).toContainElement(
      screen.getByRole("article", { name: "Keevah 1.21.0" }),
    );
    await user.click(toggle);
    expect(screen.queryByRole("article", { name: "Keevah 1.21.0" })).toBeNull();
  });

  it("has no Older releases button when there are three releases or fewer", () => {
    renderNews(RELEASES.slice(0, 3));
    expect(screen.getAllByRole("article")).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Older releases" })).toBeNull();
  });

  it("links to Updates only when asked to (super admins), in the link colour that follows the Brand", () => {
    renderNews(RELEASES, true);
    const link = screen.getByRole("link", { name: /Updates/ });
    expect(link).toHaveAttribute("href", "/system");
    expect(link).toHaveClass("text-primary");
    expect(screen.getByRole("button", { name: "Older releases" })).toHaveClass("text-primary");
  });

  it("has no Updates link otherwise", () => {
    renderNews();
    expect(screen.queryByRole("link", { name: /Updates/ })).toBeNull();
  });

  it("renders nothing with no releases", () => {
    const { container } = renderNews([]);
    expect(container.querySelector("article")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

// A real changelog item (1.19.0, Background downloads): 1,496 characters with its title.
const LONG_TITLE = "Background downloads";
const LONG_FIRST =
  "Report downloads of 5,000 rows or more, for ready-made reports and templates alike, are prepared in the background and listed under Downloads on the Reports page, which refreshes by itself.";
const LONG_TEXT =
  LONG_FIRST +
  " When one is ready, the person who asked gets an email (a link to Downloads when the public address is set, otherwise where to find it), with no caller details and no attachment, sent only over an encrypted connection. Only that person can download it, while their access is unchanged, for 24 hours. Limits: 2 being prepared per person, 5 per organisation and 20 on the server; background Excel and CSV stop at 100,000 rows and PDF at 5,000. The all-organisations view never creates one: over 5,000 rows (5,000 calls for a summary report) it asks you to choose one organisation. A caller erase deletes the downloads that name the caller, directly or through a template; every other ready download of the organisation expires, and any being prepared is discarded and rebuilt. Clear history deletes all of the organisation's downloads. Removing the member, permanently deleting the account, and data retention (for downloads whose dates reach into purged days) end the downloads concerned. Deleting a template fails its waiting or running downloads; a finished file stays for its 24 hours. Files are left out of organisation backups, and every step is in the audit log. On Windows the preparing work has no lowered priority, and streamed Excel column widths come from the first 1,000 rows.";
// One sentence of about 260 characters: no full stop to end at within 200, so the preview stops at a word.
const RUN_ON =
  "Under Settings, Branding, an organisation with branding allowed picks one of six themes, each with a light and a dark version, and can add an Accent and a Sidebar colour to its Brand colour while Keevah keeps the text on each one readable on every surface it uses";

function newest(groups: Release["groups"]): Release[] {
  return [release("1.23.0", "2026-12-10", "Summary.", groups)];
}

describe("WhatsNew: long items", () => {
  it("has a 1,496-character fixture, as long as the longest real item", () => {
    expect(LONG_TITLE.length + LONG_TEXT.length).toBe(1496);
  });

  it("shows a long item's title and first sentence, with Show more for the rest", async () => {
    const { user } = renderNews(newest([{ label: "Added", items: [{ title: LONG_TITLE, text: LONG_TEXT }, { title: "Short", text: "A short one." }] }]));
    const item = screen.getByText(`${LONG_TITLE}.`).closest("li")!;
    expect(item).toHaveTextContent(`${LONG_TITLE}. ${LONG_FIRST} …`);
    expect(item).not.toHaveTextContent("Clear history deletes");
    const more = within(item).getByRole("button", { name: `Show more about ${LONG_TITLE}` });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(more).toHaveClass("min-h-11", "sm:min-h-6"); // 44 px on a phone, 24 px (WCAG 2.5.8) from 640 px
    const body = document.getElementById(more.getAttribute("aria-controls")!)!;
    expect(item).toContainElement(body);

    await user.click(more);
    expect(more).toHaveAttribute("aria-expanded", "true");
    expect(more).toHaveAccessibleName(`Show less about ${LONG_TITLE}`);
    expect(body).toHaveTextContent(LONG_TEXT);
    expect(item).not.toHaveTextContent("…");

    await user.click(more);
    expect(item).not.toHaveTextContent("Clear history deletes");
    // The short one has nothing to open.
    expect(within(screen.getByText("Short.").closest("li")!).queryByRole("button")).toBeNull();
  });

  it("cuts a long first sentence at a word, at most about 200 characters", () => {
    expect(RUN_ON.length).toBeGreaterThan(250);
    const shown = preview(RUN_ON);
    expect(shown.endsWith("…")).toBe(true);
    const kept = shown.slice(0, -1);
    expect(kept.length).toBeLessThanOrEqual(200);
    expect(RUN_ON.startsWith(kept)).toBe(true);
    expect(RUN_ON[kept.length]).toBe(" "); // ends on a whole word
    expect(preview(LONG_TEXT)).toBe(`${LONG_FIRST} …`);
  });

  it("counts the details too, and hides them until Show more", async () => {
    const details = [
      "Keevah, Corporate Blue, Emerald, Slate, Sand and High Contrast, each in light and dark.",
      "An Accent and a Sidebar colour beside the Brand colour, kept readable by Keevah.",
      "Inter, IBM Plex Sans, Noto Sans, IBM Plex Sans Arabic, or a font file you upload.",
    ];
    const { user } = renderNews(newest([{ label: "Added", items: [{ title: "Themes", text: "Six themes, each in light and dark, chosen under Settings → Branding.", details }] }]));
    const item = screen.getByText("Themes.").closest("li")!;
    expect(within(item).queryByRole("list")).toBeNull();
    await user.click(within(item).getByRole("button", { name: "Show more about Themes" }));
    expect(within(within(item).getByRole("list")).getAllByRole("listitem")).toHaveLength(3);
  });

  it("names an untitled item's button for the change", () => {
    renderNews(newest([{ label: "Changed", items: [{ title: null, text: RUN_ON + ". " + RUN_ON }] }]));
    expect(screen.getByRole("button", { name: "Show more about this change" })).toBeInTheDocument();
  });
});

describe("WhatsNew: many changes in the newest release", () => {
  const items = (n: number, from = 1) => Array.from({ length: n }, (_, i) => ({ title: `Change ${from + i}`, text: "Text." }));

  it("shows five, then Show all N changes for the rest", async () => {
    const { user } = renderNews(newest([{ label: "Added", items: items(4) }, { label: "Fixed", items: items(3, 5) }]));
    const article = screen.getByRole("article", { name: "Keevah 1.23.0" });
    expect(within(article).getAllByRole("listitem")).toHaveLength(5);
    expect(within(article).queryByText("Change 6.")).toBeNull();
    const all = within(article).getByRole("button", { name: "Show all 7 changes" });
    expect(all).toHaveAttribute("aria-expanded", "false");
    expect(article).toContainElement(document.getElementById(all.getAttribute("aria-controls")!));
    await user.click(all);
    expect(within(article).getAllByRole("listitem")).toHaveLength(7);
    expect(all).toHaveAttribute("aria-expanded", "true");
    expect(all).toHaveAccessibleName("Show fewer changes");
  });

  it("has no Show all with five changes or fewer", () => {
    renderNews(newest([{ label: "Added", items: items(5) }]));
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("keeps two groups with the same name apart (keyed by place, not label)", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    renderNews(newest([{ label: "Fixed", items: items(1) }, { label: "Fixed", items: items(1, 2) }]));
    expect(screen.getAllByRole("heading", { level: 4, name: "Fixed" })).toHaveLength(2);
    expect(error.mock.calls.flat().join(" ")).not.toMatch(/same key/);
  });
});
