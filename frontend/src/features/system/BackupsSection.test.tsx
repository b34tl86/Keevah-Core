import { act, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { BackupStatus } from "@/types/api";
import { systemKeys } from "./api";
import { BackupsSection } from "./BackupsSection";

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

const LAST_NIGHT: BackupStatus = {
  configured: true,
  last: {
    at: "2026-10-26T02:30:00",
    ok: true,
    size_bytes: 13_002_342,
    detail: "Saved 12.4 MB as keevah-backup-20261026T023000Z.tar.gz.age.",
  },
  next_run_at: "2026-10-27T02:30:00",
  keep: 14,
  copies: 3,
};

const JUST_NOW: BackupStatus = {
  ...LAST_NIGHT,
  last: {
    at: "2026-10-26T11:04:00",
    ok: true,
    size_bytes: 13_526_630,
    detail: "Saved 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age.",
  },
  copies: 4,
};

const NOT_SET_UP: BackupStatus = { configured: false, last: null, next_run_at: null, keep: 14, copies: 0 };

/**
 * GET /api/system/backups answers `status()`; POST /run answers each of `runs` in turn (the last one repeats).
 * Returns how many backups were asked for.
 */
function mockBackups(status: () => BackupStatus, runs: Array<() => Response> = []) {
  const posts: number[] = [];
  server.use(
    http.get("/api/system/backups", () => HttpResponse.json(status())),
    http.post("/api/system/backups/run", () => {
      posts.push(posts.length);
      const answer = runs[Math.min(posts.length, runs.length) - 1];
      return answer ? answer() : HttpResponse.json({ started: true }, { status: 202 });
    }),
  );
  return posts;
}

/** The value beside a term in the section's facts ("Last backup" → "26 Oct 2026, 02:30 UTC"). */
function fact(section: HTMLElement, term: string) {
  return within(section).getByText(term, { selector: "dt" }).nextElementSibling;
}

async function backupsSection() {
  return screen.findByRole("region", { name: "Backups" });
}

afterEach(() => vi.useRealTimers());

describe("BackupsSection", () => {
  it("backups shows last time, result, size, copies and next run", async () => {
    mockBackups(() => LAST_NIGHT);
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Last backup", { selector: "dt" })).toBeInTheDocument();
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 02:30 UTC");
    expect(fact(section, "Result")).toHaveTextContent("Succeeded");
    expect(fact(section, "Size")).toHaveTextContent("12.4 MB");
    expect(fact(section, "Copies kept")).toHaveTextContent("3 (up to 14)");
    expect(fact(section, "Next backup")).toHaveTextContent("27 Oct 2026, 02:30 UTC");
    expect(within(section).getByText("Saved 12.4 MB as keevah-backup-20261026T023000Z.tar.gz.age.")).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Back up now" })).toBeInTheDocument();
  });

  it("a failed backup says so, with the reason, and no size", async () => {
    mockBackups(() => ({
      ...LAST_NIGHT,
      last: { at: "2026-10-26T02:30:00", ok: false, size_bytes: null, detail: "The backup folder /mnt/nas/keevah isn't there." },
    }));
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Result", { selector: "dt" })).toBeInTheDocument();
    expect(fact(section, "Result")).toHaveTextContent("Failed");
    expect(within(section).queryByText("Size", { selector: "dt" })).not.toBeInTheDocument();
    expect(within(section).getByText("The backup folder /mnt/nas/keevah isn't there.")).toBeInTheDocument();
  });

  it("before the first backup it says none yet and when the first runs", async () => {
    mockBackups(() => ({ ...LAST_NIGHT, last: null, copies: 0 }));
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Last backup", { selector: "dt" })).toBeInTheDocument();
    expect(fact(section, "Last backup")).toHaveTextContent("None yet");
    expect(within(section).queryByText("Result", { selector: "dt" })).not.toBeInTheDocument();
    expect(fact(section, "Next backup")).toHaveTextContent("27 Oct 2026, 02:30 UTC");
  });

  it("not set up shows how to set it up", async () => {
    mockBackups(() => NOT_SET_UP);
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Not set up")).toBeInTheDocument();
    expect(within(section).getByText("BACKUP_DIR")).toBeInTheDocument();
    expect(within(section).getByText("BACKUP_AGE_RECIPIENT")).toBeInTheDocument();
    expect(section).toHaveTextContent(/restart Keevah/);
    // Nothing to press until it's set up: the API would only refuse.
    expect(within(section).queryByRole("button", { name: "Back up now" })).not.toBeInTheDocument();
  });

  it("Back up now posts and announces; 429 shown inline", async () => {
    let status = LAST_NIGHT;
    const posts = mockBackups(
      () => status,
      [
        () => {
          status = JUST_NOW; // a small database: done by the time the page asks again
          return HttpResponse.json({ started: true }, { status: 202 });
        },
        () => HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429 }),
      ],
    );
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    const button = await within(section).findByRole("button", { name: "Back up now" });

    await user.click(button);
    const announced = within(section).getByRole("status");
    expect(await within(announced).findByText("Backup finished")).toBeInTheDocument();
    expect(announced).toHaveTextContent("Saved 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age.");
    // Said once, in the announcement, not again beside the facts.
    expect(within(section).getAllByText("Saved 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age.")).toHaveLength(1);
    expect(posts).toHaveLength(1);
    // The facts are the new run's, not last night's.
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 11:04 UTC");
    expect(fact(section, "Copies kept")).toHaveTextContent("4 (up to 14)");

    await user.click(button);
    expect(await within(section).findByRole("alert")).toHaveTextContent("You can start another backup in a few minutes.");
    expect(posts).toHaveLength(2);
    expect(section).not.toHaveTextContent("Rate limit exceeded");
  });

  it("a backup already running is followed to its result, and a press while waiting starts nothing", async () => {
    let status = LAST_NIGHT;
    const posts = mockBackups(
      () => status,
      [() => HttpResponse.json({ detail: "A backup is running now." }, { status: 409 })],
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    const button = await within(section).findByRole("button", { name: "Back up now" });

    await user.click(button);
    const announced = within(section).getByRole("status");
    expect(await within(announced).findByText("A backup is already running.")).toBeInTheDocument();
    expect(announced).toHaveTextContent("Its result shows here when it's done.");
    expect(within(section).queryByRole("alert")).not.toBeInTheDocument();
    expect(button).toHaveAttribute("aria-disabled", "true");

    await user.click(button);
    expect(posts).toHaveLength(1);

    status = JUST_NOW; // the nightly run finishes; the page asks again every few seconds
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(await within(announced).findByText("Backup finished")).toBeInTheDocument();
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 11:04 UTC");
    expect(button).not.toHaveAttribute("aria-disabled");
  });

  it("a failed refresh keeps the last figures on screen, with a Couldn't refresh line", async () => {
    let answer: () => Response = () => HttpResponse.json(LAST_NIGHT);
    mockBackups(() => LAST_NIGHT);
    server.use(http.get("/api/system/backups", () => answer()));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    const button = await within(section).findByRole("button", { name: "Back up now" });

    // The run starts; every request after that fails for a while (the server is restarting, say).
    answer = () => HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 });
    await user.click(button);
    const announced = within(section).getByRole("status");
    expect(await within(announced).findByText("Couldn't refresh")).toBeInTheDocument();
    expect(announced).toHaveTextContent("What's shown may be out of date.");
    // Still the figures it had, not an error in their place.
    expect(within(section).queryByText("Couldn't load the backups")).not.toBeInTheDocument();
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 02:30 UTC");
    expect(within(announced).getByText("Backing up…")).toBeInTheDocument();

    // The next request works: the run's result, and the line goes.
    answer = () => HttpResponse.json(JUST_NOW);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(await within(announced).findByText("Backup finished")).toBeInTheDocument();
    expect(announced).not.toHaveTextContent("Couldn't refresh");
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 11:04 UTC");
  });

  it("a failed refresh keeps the set-up steps on screen too", async () => {
    let answer: () => Response = () => HttpResponse.json(NOT_SET_UP);
    server.use(http.get("/api/system/backups", () => answer()));
    const { queryClient } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Not set up")).toBeInTheDocument();

    answer = () => HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: systemKeys.backups });
    });
    expect(await within(within(section).getByRole("status")).findByText("Couldn't refresh")).toBeInTheDocument();
    expect(within(section).getByText("Not set up")).toBeInTheDocument();
    expect(within(section).queryByText("Couldn't load the backups")).not.toBeInTheDocument();
  });

  it("with nothing loaded yet, a failed request shows the error with a way to retry", async () => {
    server.use(http.get("/api/system/backups", () => HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 })));
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    expect(await within(section).findByText("Couldn't load the backups")).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: /try again/i })).toBeInTheDocument();
    expect(within(section).queryByText("Couldn't refresh")).not.toBeInTheDocument();
  });

  it("a press that 409s and then 429s explains both plainly", async () => {
    const posts = mockBackups(
      () => LAST_NIGHT,
      [
        () => HttpResponse.json({ detail: "A backup is running now." }, { status: 409 }),
        () => HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429 }),
      ],
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    const button = await within(section).findByRole("button", { name: "Back up now" });
    await user.click(button);
    const announced = within(section).getByRole("status");
    expect(await within(announced).findByText("A backup is already running.")).toBeInTheDocument();

    // No result in 15 minutes (the server restarted mid-run, say): the page stops waiting and says so.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15 * 60_000);
    });
    expect(announced).toHaveTextContent("No result after 15 minutes.");
    expect(button).not.toHaveAttribute("aria-disabled");

    await user.click(button);
    expect(await within(section).findByRole("alert")).toHaveTextContent("You can start another backup in a few minutes.");
    expect(posts).toHaveLength(2);
  });
});
