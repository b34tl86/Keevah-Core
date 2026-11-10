import { act, screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { BackupStatus } from "@/types/api";
import { systemKeys, type BackupPreflight } from "./api";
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

const PREFLIGHT: BackupPreflight = {
  configured: true,
  running: false,
  wait_seconds: null,
  kept: 0,
  kept_max: 10,
  estimated_bytes: 13_002_342,
  places: [],
  enough: true,
  warning: null,
};

/**
 * GET /api/system/backups answers `status()`; POST /run answers each of `runs` in turn (the last one repeats);
 * the dialog's preflight finds room. Returns the bodies of the backups asked for.
 */
function mockBackups(status: () => BackupStatus, runs: Array<() => Response> = []) {
  const posts: unknown[] = [];
  server.use(
    http.get("/api/system/backups", () => HttpResponse.json(status())),
    http.get("/api/system/backups/preflight", () => HttpResponse.json(PREFLIGHT)),
    http.post("/api/system/backups/run", async ({ request }) => {
      posts.push(await request.json());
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

/** Back up now, then Start backup with the dialog's defaults (everything, to the backup location). */
async function startFromDialog(user: UserEvent, section: HTMLElement, beforeStart?: () => void) {
  await user.click(await within(section).findByRole("button", { name: "Back up now" }));
  const dialog = await screen.findByRole("dialog", { name: "Back up now" });
  beforeStart?.();
  await user.click(within(dialog).getByRole("button", { name: "Start backup" }));
  return dialog;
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
    expect(within(section).getAllByRole("link", { name: /Settings → Backups|Backup settings/ })[0]).toHaveAttribute(
      "href",
      "/settings/backups",
    );
    // Nothing to press until it's set up: the API would only refuse.
    expect(within(section).queryByRole("button", { name: "Back up now" })).not.toBeInTheDocument();
  });

  it("Back up now opens a dialog, starts a backup, and announces it there and on the page; 429 shown in the dialog", async () => {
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

    let dialog = await startFromDialog(user, section);
    expect(await within(within(dialog).getByRole("status")).findByText("Backup finished")).toBeInTheDocument();
    expect(posts).toEqual([{ scope: "everything", destination: "location", keep: false }]);
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    const announced = within(section).getByRole("status");
    expect(within(announced).getByText("Backup finished")).toBeInTheDocument();
    expect(announced).toHaveTextContent("Saved 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age.");
    // Said once, in the announcement, not again beside the facts.
    expect(within(section).getAllByText("Saved 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age.")).toHaveLength(1);
    // The facts are the new run's, not last night's.
    expect(fact(section, "Last backup")).toHaveTextContent("26 Oct 2026, 11:04 UTC");
    expect(fact(section, "Copies kept")).toHaveTextContent("4 (up to 14)");

    dialog = await startFromDialog(user, section);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("You can start another backup in a few minutes.");
    expect(posts).toHaveLength(2);
    expect(dialog).not.toHaveTextContent("Rate limit exceeded");
  });

  it("the dialog sends what to include, where, the label and Keep", async () => {
    const posts = mockBackups(() => LAST_NIGHT);
    const preflights: Array<Record<string, string>> = [];
    server.use(
      http.get("/api/tenants", () =>
        HttpResponse.json([
          { id: 7, name: "Harbourline" },
          { id: 9, name: "Desert Rose" },
        ]),
      ),
      http.get("/api/system/backups/preflight", ({ request }) => {
        preflights.push(Object.fromEntries(new URL(request.url).searchParams));
        return HttpResponse.json({ ...PREFLIGHT, kept: 2 });
      }),
    );
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    await user.click(await within(section).findByRole("button", { name: "Back up now" }));
    const dialog = await screen.findByRole("dialog", { name: "Back up now" });

    expect(within(dialog).getByRole("group", { name: "What to include" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "Where to save it" })).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /Everything/ })).toBeChecked();
    expect(await within(dialog).findByText("About 12.4 MB to copy before compression.")).toBeInTheDocument();
    expect(within(dialog).getByText(/Up to 10 can be kept; 2 are now/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("radio", { name: /One organisation/ }));
    await user.click(within(dialog).getByRole("button", { name: "Start backup" }));
    expect(within(dialog).getByText("Choose the organisation to back up.")).toBeInTheDocument();
    expect(posts).toHaveLength(0);
    const org = within(dialog).getByRole("combobox", { name: "Organisation" });
    await within(dialog).findByRole("option", { name: "Desert Rose" });
    await user.selectOptions(org, "Desert Rose");

    // Download only can't be kept.
    await user.click(within(dialog).getByRole("radio", { name: /Download to this computer/ }));
    expect(within(dialog).getByRole("checkbox", { name: "Keep this backup" })).toBeDisabled();
    expect(within(dialog).getByText("Only a backup saved to the backup location can be kept.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: "Both" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "Keep this backup" }));
    await user.type(within(dialog).getByRole("textbox", { name: "Label (optional)" }), "  Before changing its set-up ");
    await user.click(within(dialog).getByRole("button", { name: "Start backup" }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({
      scope: "organisation",
      organisation_id: 9,
      destination: "both",
      label: "Before changing its set-up",
      keep: true,
    });
    expect(preflights.at(-1)).toMatchObject({ scope: "organisation", organisation_id: "9", destination: "both" });
    expect(await within(dialog).findByText("You can close this: the backup carries on, and the page shows how it went.")).toBeInTheDocument();
  });

  it("the dialog says when there's no room or it's too soon, and offers to follow one that's running", async () => {
    const posts = mockBackups(() => LAST_NIGHT);
    let preflight: BackupPreflight = {
      ...PREFLIGHT,
      enough: false,
      warning: "There isn't enough free space in the backup folder (/srv/b) for a backup.",
    };
    server.use(http.get("/api/system/backups/preflight", () => HttpResponse.json(preflight)));
    const { user } = renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    await user.click(await within(section).findByRole("button", { name: "Back up now" }));
    let dialog = await screen.findByRole("dialog", { name: "Back up now" });
    expect(await within(dialog).findByText(/There isn't enough free space in the backup folder/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Start backup" })).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    preflight = { ...PREFLIGHT, wait_seconds: 420 };
    await user.click(within(section).getByRole("button", { name: "Back up now" }));
    dialog = await screen.findByRole("dialog", { name: "Back up now" });
    expect(await within(dialog).findByText(/You can start another in 7 minutes/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    preflight = { ...PREFLIGHT, running: true };
    await user.click(within(section).getByRole("button", { name: "Back up now" }));
    dialog = await screen.findByRole("dialog", { name: "Back up now" });
    await user.click(await within(dialog).findByRole("button", { name: "Follow it" }));
    expect(within(within(dialog).getByRole("status")).getByText("A backup is already running.")).toBeInTheDocument();
    expect(posts).toHaveLength(0);
  });

  it("a running backup's step and size so far show on the page, then its download", async () => {
    let status: BackupStatus = { ...LAST_NIGHT, running: { phase: "encrypting", bytes: 5_242_880, destination: "location" } };
    mockBackups(() => status);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderPage(<BackupsSection />, { path: "/system", me: superMe });
    const section = await backupsSection();
    const announced = await within(section).findByRole("status");
    expect(await within(announced).findByText("A backup is already running.")).toBeInTheDocument();
    expect(announced).toHaveTextContent("Encrypting, 5.0 MB so far.");

    status = { ...LAST_NIGHT, running: { phase: "saving", bytes: null, destination: "download" } };
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(await within(announced).findByText("Getting the download ready.")).toBeInTheDocument();

    status = {
      ...JUST_NOW,
      last: {
        ...JUST_NOW.last!,
        detail: "Made 12.9 MB as keevah-backup-20261026T110400Z.tar.gz.age, ready to download for an hour.",
        download: {
          name: "keevah-backup-20261026T110400Z.tar.gz.age",
          sha256: "ab".repeat(32),
          size_bytes: 13_526_630,
          until: "2026-10-26T12:04:00",
        },
      },
    };
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(await within(announced).findByText("Backup finished")).toBeInTheDocument();
    const link = within(announced).getByRole("link", { name: /Download/ });
    expect(link).toHaveAttribute("href", "/api/system/backups/archives/keevah-backup-20261026T110400Z.tar.gz.age/download");
    expect(announced).toHaveTextContent(`SHA-256 ${"ab".repeat(32)}`);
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

    const dialog = await startFromDialog(user, section);
    expect(await within(within(dialog).getByRole("status")).findByText("A backup is already running.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close" }));

    const announced = within(section).getByRole("status");
    expect(within(announced).getByText("A backup is already running.")).toBeInTheDocument();
    expect(announced).toHaveTextContent("Its result shows here when it's done.");
    const button = within(section).getByRole("button", { name: "Back up now" });
    expect(button).toHaveAttribute("aria-disabled", "true");

    await user.click(button);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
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

    // The run starts; every request after that fails for a while (the server is restarting, say).
    const dialog = await startFromDialog(user, section, () => {
      answer = () => HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 });
    });
    expect(await within(dialog).findByText("Backing up…")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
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
    const dialog = await startFromDialog(user, section);
    expect(await within(dialog).findByText("A backup is already running.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    const announced = within(section).getByRole("status");

    // No result in 15 minutes (the server restarted mid-run, say): the page stops waiting and says so.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15 * 60_000);
    });
    expect(announced).toHaveTextContent("No result after 15 minutes.");
    expect(within(section).getByRole("button", { name: "Back up now" })).not.toHaveAttribute("aria-disabled");

    const again = await startFromDialog(user, section);
    expect(await within(again).findByRole("alert")).toHaveTextContent("You can start another backup in a few minutes.");
    expect(posts).toHaveLength(2);
  });
});
