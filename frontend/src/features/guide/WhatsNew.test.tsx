import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { makeMe, renderPage } from "@/test/render";
import type { Release } from "./whats-new";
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
    expect(box.getByText("Latest")).toBeInTheDocument();
    expect(box.getByText("Each organisation can have its own look.")).toBeInTheDocument();
    expect(box.getByRole("heading", { level: 4, name: "Added" })).toBeInTheDocument();
    expect(box.getByRole("heading", { level: 4, name: "Fixed" })).toBeInTheDocument();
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

  it("links to Updates only when asked to (super admins)", () => {
    renderNews(RELEASES, true);
    expect(screen.getByRole("link", { name: /Updates/ })).toHaveAttribute("href", "/system");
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
