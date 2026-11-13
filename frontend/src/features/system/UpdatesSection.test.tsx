import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { UpdateBackupPlan, UpdatesView } from "./api";
import { localInputToUtc } from "./updates";
import { UpdatesSection } from "./UpdatesSection";

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

const UP_TO_DATE: UpdatesView = {
  available: true,
  installed: "1.4.0",
  check: { at: "2026-11-05T08:00:00", ok: true, error: null, last_ok_at: "2026-11-05T08:00:00" },
  latest: null,
  notes: [],
  scheduled: null,
  preparing: null,
  run: null,
  log: [],
  live_calls: 0,
  backups: true,
  backup_for: null,
  github_token: { configured: false, last4: null },
};

/** A naive UTC time `days` ago, as the API sends them. */
const daysAgo = (days: number) => new Date(Date.now() - days * 86_400_000 - 60_000).toISOString().replace("Z", "");

const PLAN_SET_UP: UpdateBackupPlan = {
  configured: true,
  location: "the backup folder /srv/backups",
  free_bytes: 5 * 1024 ** 3,
  needed_bytes: 1024 ** 3,
  enough: true,
  warning: null,
  last_backup_at: daysAgo(3),
  has_key: true,
  kept: 1,
  kept_max: 10,
};
const PLAN_NONE: UpdateBackupPlan = { ...PLAN_SET_UP, configured: false, location: null, free_bytes: null, needed_bytes: null, last_backup_at: null, has_key: false };

const AVAILABLE: UpdatesView = {
  ...UP_TO_DATE,
  latest: "1.5.0",
  notes: [{ version: "1.5.0", date: "2026-11-20", body: "Updates from the dashboard.\n\n### Added\n\n- **An Updates section** on `System health`.\n  It checks daily." }],
  live_calls: 2,
  backups: false,
};

const RUNNING: UpdatesView = {
  ...AVAILABLE,
  run: { id: "r1", from: "1.4.0", to: "1.5.0", step: "installing", outcome: null, detail: null, started_at: "2026-11-05T12:00:00", finished_at: null },
  log: ["12:00:01 Getting the releases from GitHub", "12:00:05 Installing v1.5.0"],
};

function mockUpdates(view: () => UpdatesView | Response, post?: (body: unknown) => Response, plan: UpdateBackupPlan = PLAN_SET_UP) {
  const posts: unknown[] = [];
  const deletes: number[] = [];
  const continued: number[] = [];
  server.use(
    http.get("/api/system/updates/backup-plan", () => HttpResponse.json(plan)),
    http.post("/api/system/updates/continue", () => {
      continued.push(1);
      return HttpResponse.json(RUNNING);
    }),
    http.delete("/api/system/updates/preparing", () => HttpResponse.json(AVAILABLE)),
    http.get("/api/system/updates", () => {
      const answer = view();
      return answer instanceof Response ? answer : HttpResponse.json(answer);
    }),
    http.post("/api/system/updates/check", () => HttpResponse.json(AVAILABLE)),
    http.post("/api/system/updates", async ({ request }) => {
      const body = await request.json();
      posts.push(body);
      return post ? post(body) : HttpResponse.json(RUNNING, { status: 202 });
    }),
    http.delete("/api/system/updates/scheduled", () => {
      deletes.push(1);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return { posts, deletes, continued };
}

const render = () => renderPage(<UpdatesSection />, { path: "/system", me: superMe });
const section = () => screen.findByRole("region", { name: "Updates" });

afterEach(() => vi.useRealTimers());

describe("UpdatesSection", () => {
  it("says an installation without the installer's updater is updated by hand", async () => {
    mockUpdates(() => ({ ...UP_TO_DATE, available: false }));
    render();
    expect(await within(await section()).findByText(/This installation is updated by hand/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check now" })).not.toBeInTheDocument();
  });

  it("says when Keevah is up to date, and Check now finds a release", async () => {
    mockUpdates(() => UP_TO_DATE);
    const { user } = render();
    const region = await section();
    expect(await within(region).findByText("Keevah is up to date")).toBeInTheDocument();
    expect(within(region).getByText(/^Last checked /)).toBeInTheDocument();

    await user.click(within(region).getByRole("button", { name: "Check now" }));
    expect(await within(region).findByRole("button", { name: "Update now" })).toBeInTheDocument();
    expect(within(region).getByText("New")).toBeInTheDocument();
  });

  it("shows what's new in the release, from its changelog", async () => {
    mockUpdates(() => AVAILABLE);
    render();
    const notes = await within(await section()).findByRole("article", { name: "Keevah 1.5.0" });
    expect(notes).toHaveTextContent("2026-11-20");
    expect(within(notes).getByText("An Updates section").tagName).toBe("STRONG");
    expect(within(notes).getByText("System health").tagName).toBe("CODE");
    expect(within(notes).getByRole("listitem")).toHaveTextContent("An Updates section on System health. It checks daily.");
  });

  it("Update now warns about live calls and backups, and needs the password", async () => {
    let first = true;
    const { posts } = mockUpdates(
      () => AVAILABLE,
      () => {
        if (first) {
          first = false;
          return HttpResponse.json(
            { detail: [{ loc: ["body", "current_password"], msg: "That password isn't right.", type: "value_error" }] },
            { status: 400 },
          );
        }
        return HttpResponse.json(RUNNING, { status: 202 });
      },
    );
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Update now" }));

    const dialog = await screen.findByRole("dialog", { name: "Update to Keevah 1.5.0 now?" });
    expect(dialog).toHaveTextContent("2 calls are in progress. They get 20 seconds to finish, then go to the fallback extension.");
    expect(dialog).toHaveTextContent("A full backup is saved to the backup folder /srv/backups (5.0 GB free) before updating.");
    expect(dialog).toHaveTextContent("labelled “Before update to 1.5.0”");
    expect(dialog).toHaveTextContent("Last backup: 3 days ago.");
    expect(within(dialog).getByRole("checkbox", { name: /Back up first/ })).toBeChecked();
    expect(dialog).toHaveTextContent("If the install fails, the version you have now is put back.");

    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    expect(await within(dialog).findByText("Enter your password.")).toBeInTheDocument();
    expect(posts).toHaveLength(0);

    const password = within(dialog).getByLabelText("Current password");
    await user.type(password, "wrong");
    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    expect(await within(dialog).findByText("That password isn't right.")).toBeInTheDocument();
    expect(password).toHaveAttribute("aria-invalid", "true");

    await user.clear(password);
    await user.type(password, "right one");
    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    expect(await screen.findByText(/Updating to Keevah 1.5.0. The dashboard is unavailable/)).toBeInTheDocument();
    expect(posts).toEqual([
      { current_password: "wrong", backup: "location" },
      { current_password: "right one", backup: "location" },
    ]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("schedules for a time in this browser's zone, sent as UTC, and cancels it", async () => {
    let view: UpdatesView = AVAILABLE;
    const { posts, deletes } = mockUpdates(
      () => view,
      (body) => {
        const at = (body as { at: string }).at;
        view = {
          ...AVAILABLE,
          scheduled: {
            at: at.replace("Z", "").replace(/\.\d+$/, ""),
            version: "1.5.0",
            by: "Sam Super",
            backup: { mode: "location", also_download: false, if_set_up: false },
          },
        };
        return HttpResponse.json(view, { status: 202 });
      },
    );
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule the update to Keevah 1.5.0" });
    expect(dialog).toHaveTextContent("Calls in progress at that time get 20 seconds to finish");

    const when = within(dialog).getByLabelText("When");
    expect((when as HTMLInputElement).value).toMatch(/T02:00$/); // tomorrow at 02:00 to start with
    await user.clear(when);
    await user.type(when, "2026-11-07T03:30");
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Schedule update" }));

    const region = await section();
    expect(await within(region).findByText(/will be installed on/)).toBeInTheDocument();
    expect(region).toHaveTextContent("scheduled by Sam Super");
    expect(region).toHaveTextContent("A backup is taken first.");
    expect(posts).toEqual([{ current_password: "pw", at: new Date("2026-11-07T03:30").toISOString(), backup: "location" }]);

    view = AVAILABLE;
    await user.click(within(region).getByRole("button", { name: "Cancel update" }));
    expect(await within(region).findByRole("button", { name: "Update now" })).toBeInTheDocument();
    expect(deletes).toHaveLength(1);
  });

  it("follows a running update through the restart to its result", async () => {
    let answer: () => UpdatesView | Response = () => RUNNING;
    mockUpdates(() => answer());
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render();
    const region = await section();
    expect(await within(region).findByRole("status")).toHaveTextContent("Updating to Keevah 1.5.0.");
    const steps = within(region).getByRole("list", { name: "Update steps" });
    expect(within(steps).getByText(/Installing and restarting/)).toHaveAttribute("aria-current", "step");
    expect(within(steps).queryByText(/Backing up/)).not.toBeInTheDocument(); // backups aren't set up
    expect(within(region).getByText("The update's log")).toBeInTheDocument();

    answer = () => new HttpResponse(null, { status: 502 }); // Keevah is restarting
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3_000);
    });
    expect(await within(region).findByText("Keevah is restarting. This page carries on once it's back.")).toBeInTheDocument();

    answer = () => ({
      ...RUNNING,
      installed: "1.5.0",
      latest: null,
      run: { ...RUNNING.run!, step: "done", outcome: "succeeded", detail: "Updated to 1.5.0.", finished_at: "2026-11-05T12:03:00" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(await within(region).findByText(/Updated from Keevah 1.4.0 to 1.5.0 on/)).toBeInTheDocument();
    expect(within(region).getByText("Keevah is up to date")).toBeInTheDocument();
  });

  it("says plainly when an update failed and the old version was put back", async () => {
    mockUpdates(() => ({
      ...AVAILABLE,
      log: RUNNING.log,
      run: { ...RUNNING.run!, step: "done", outcome: "rolled_back", detail: "The installer failed, so Keevah 1.4.0 was put back. See the log.", finished_at: "2026-11-05T12:05:00" },
    }));
    render();
    const alert = await within(await section()).findByRole("alert");
    expect(alert).toHaveTextContent("The update to Keevah 1.5.0 failed, so Keevah 1.4.0 was put back");
    expect(within(alert).getByText("The update's log")).toBeInTheDocument();
  });

  it("says when the update stopped before it started, and why", async () => {
    mockUpdates(() => ({
      ...AVAILABLE,
      preparing: { version: "1.5.0", step: "stopped", error: "The backup failed, so nothing was changed: disk full", at: "2026-11-05T12:00:00", backup: null },
    }));
    render();
    const alert = await within(await section()).findByRole("alert");
    expect(alert).toHaveTextContent("The update to Keevah 1.5.0 didn't start");
    expect(alert).toHaveTextContent("The backup failed, so nothing was changed: disk full");
  });

  it("unticking Back up first needs the I understand box", async () => {
    const { posts } = mockUpdates(() => AVAILABLE);
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Update now" }));
    const dialog = await screen.findByRole("dialog", { name: "Update to Keevah 1.5.0 now?" });
    await user.click(await within(dialog).findByRole("checkbox", { name: /Back up first/ }));
    expect(dialog).toHaveTextContent("Without a backup there's no way back");
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    expect(await within(dialog).findByText("Tick this to update without a backup.")).toBeInTheDocument();
    expect(posts).toHaveLength(0);

    await user.click(within(dialog).getByRole("checkbox", { name: "I understand I can't roll back without a backup" }));
    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    await waitFor(() => expect(posts).toEqual([{ current_password: "pw", backup: "none", confirm_no_backup: true }]));
  });

  it("also downloads a copy when asked", async () => {
    const { posts } = mockUpdates(() => AVAILABLE);
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Update now" }));
    const dialog = await screen.findByRole("dialog", { name: "Update to Keevah 1.5.0 now?" });
    await user.click(await within(dialog).findByRole("checkbox", { name: /Also download a copy/ }));
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    await waitFor(() => expect(posts).toEqual([{ current_password: "pw", backup: "location", also_download: true }]));
  });

  it("without backups, offers a backup to download (with a key), setting them up, or going without", async () => {
    const { posts } = mockUpdates(() => AVAILABLE, undefined, PLAN_NONE);
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Update now" }));
    const dialog = await screen.findByRole("dialog", { name: "Update to Keevah 1.5.0 now?" });
    expect(await within(dialog).findByText(/Backups aren't set up, so nothing is saved automatically/)).toBeInTheDocument();
    expect(dialog).toHaveTextContent("No full backup has been taken yet.");
    expect(within(dialog).getByRole("radio", { name: /Download a backup to this computer, then update/ })).toBeChecked();

    await user.click(within(dialog).getByRole("radio", { name: /Set up backups/ }));
    expect(within(dialog).getByRole("link", { name: "Set up backups" })).toHaveAttribute("href", "/settings/backups?then=update");
    expect(within(dialog).queryByLabelText("Current password")).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("radio", { name: /Download a backup/ }));
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Back up, then update" }));
    expect(await within(dialog).findByText("Paste the public key; it starts with age1.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Public key to encrypt it to"), "age1abc");
    await user.click(within(dialog).getByRole("button", { name: "Back up, then update" }));
    await waitFor(() => expect(posts).toEqual([{ current_password: "pw", backup: "download", age_recipient: "age1abc" }]));
  });

  it("a schedule without backups can't download, and says it takes one if they're set up by then", async () => {
    mockUpdates(() => AVAILABLE, undefined, PLAN_NONE);
    const { user } = render();
    await user.click(await within(await section()).findByRole("button", { name: "Schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "Schedule the update to Keevah 1.5.0" });
    expect(await within(dialog).findByText(/If they're set up before the update runs, a backup is taken first/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio", { name: /Download a backup/ })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /Set up backups/ })).toBeChecked();
  });

  it("waits for the backup to be downloaded, then carries on", async () => {
    const { continued } = mockUpdates(() => ({
      ...AVAILABLE,
      preparing: { version: "1.5.0", step: "download", error: null, at: "2026-11-05T12:00:00", backup: { mode: "download", also_download: false, if_set_up: false } },
      backup_for: {
        version: "1.5.0",
        name: "keevah-20261105T120000Z.tar.gz.age",
        label: "Before update to 1.5.0",
        at: "2026-11-05T12:00:00",
        where: null,
        kept: false,
        download: { name: "keevah-20261105T120000Z.tar.gz.age", sha256: "abc", size_bytes: 2048 },
      },
    }));
    const { user } = render();
    const region = await section();
    expect(await within(region).findByText(/The backup is ready. Download it/)).toBeInTheDocument();
    expect(within(region).getByRole("link", { name: /Download \(2.0 KB\)/ })).toBeInTheDocument();
    const steps = within(region).getByRole("list", { name: "Update steps" });
    expect(within(steps).getByText(/Downloading the backup/)).toHaveAttribute("aria-current", "step");
    await user.click(within(region).getByRole("button", { name: "I've downloaded it: update now" }));
    await waitFor(() => expect(continued).toHaveLength(1));
  });

  it("follows a rollback, and after an update offers one", async () => {
    let view: UpdatesView = {
      ...UP_TO_DATE,
      installed: "1.5.0",
      run: { id: "r2", action: "rollback", from: "1.5.0", to: "1.4.0", step: "health", outcome: null, detail: null, started_at: "2026-11-05T12:00:00", finished_at: null },
    };
    mockUpdates(() => view);
    const { unmount } = render();
    const region = await section();
    expect(await within(region).findByText(/Rolling back to Keevah 1.4.0/)).toBeInTheDocument();
    const steps = within(region).getByRole("list", { name: "Rollback steps" });
    expect(within(steps).getByText(/Checking Keevah is healthy/)).toHaveAttribute("aria-current", "step");
    unmount();

    view = { ...UP_TO_DATE, installed: "1.5.0", run: { ...RUNNING.run!, step: "done", outcome: "succeeded", finished_at: "2026-11-05T12:03:00" } };
    render();
    expect(await within(await section()).findByRole("link", { name: "Roll back to 1.4.0" })).toHaveAttribute("href", "/settings/version");
  });

  it("after the update, shows the backup taken first", async () => {
    mockUpdates(() => ({
      ...UP_TO_DATE,
      installed: "1.5.0",
      run: { ...RUNNING.run!, step: "done", outcome: "succeeded", detail: "Updated to 1.5.0.", finished_at: "2026-11-05T12:03:00" },
      backup_for: {
        version: "1.5.0",
        name: "keevah-20261105T120000Z.tar.gz.age",
        label: "Before update to 1.5.0",
        at: "2026-11-05T12:00:00",
        where: "the backup folder /srv/backups",
        kept: true,
        download: null,
      },
    }));
    render();
    expect(await within(await section()).findByText("Backup taken first: “Before update to 1.5.0”, in the backup folder /srv/backups (kept).")).toBeInTheDocument();
  });
});

describe("GitHub access", () => {
  const NO_ACCESS: UpdatesView = {
    ...UP_TO_DATE,
    check: { at: "2026-11-06T08:00:00", ok: false, error: "GitHub didn't let this server in: the repository is private. Add a GitHub token under GitHub access below, then check again.", last_ok_at: null },
  };
  const TOKEN = "github_pat_" + "Ab3".repeat(20) + "WXYZ";

  it("saves a token, which checks the releases with it, and removes it", async () => {
    mockUpdates(() => NO_ACCESS);
    const puts: unknown[] = [];
    let deleted = 0;
    server.use(
      http.put("/api/system/updates/github-token", async ({ request }) => {
        puts.push(await request.json());
        return HttpResponse.json({ ...AVAILABLE, github_token: { configured: true, last4: "WXYZ" } });
      }),
      http.delete("/api/system/updates/github-token", () => {
        deleted += 1;
        return HttpResponse.json({ ...AVAILABLE, github_token: { configured: false, last4: null } });
      }),
    );
    const { user } = render();
    const region = await section();
    expect(await within(region).findByRole("alert")).toHaveTextContent("Add a GitHub token under GitHub access below");
    const access = within(region).getByRole("form", { name: "GitHub access" });
    expect(within(access).getByText(/No token./)).toBeInTheDocument();
    expect(within(access).getByRole("button", { name: "Save token" })).toBeDisabled();
    // No token yet: how to make one, and its narrow scope, are on the page rather than behind a "?".
    expect(within(access).getByText(/Fine-grained tokens, with access to only Keevah-Core/)).toBeVisible();
    expect(within(access).queryByRole("button", { name: "More about GitHub access" })).not.toBeInTheDocument();

    await user.type(within(access).getByLabelText("Token"), `  ${TOKEN} `);
    await user.click(within(access).getByRole("button", { name: "Save token" }));
    expect(await within(region).findByRole("button", { name: "Update now" })).toBeInTheDocument();
    expect(puts).toEqual([{ token: TOKEN }]);
    expect(within(access).getByText("WXYZ")).toBeInTheDocument();
    expect(within(access).getByLabelText("New token")).toHaveValue("");
    // Saved: the steps wait behind the "?".
    expect(within(access).getByRole("button", { name: "More about GitHub access" })).toBeInTheDocument();

    await user.click(within(access).getByRole("button", { name: "Remove token" }));
    expect(await within(access).findByText(/No token./)).toBeInTheDocument();
    expect(deleted).toBe(1);
  });

  it("puts GitHub's refusal under the field, and checks the shape first", async () => {
    mockUpdates(() => NO_ACCESS);
    let calls = 0;
    server.use(
      http.put("/api/system/updates/github-token", () => {
        calls += 1;
        return HttpResponse.json(
          { detail: [{ loc: ["body", "token"], msg: "GitHub didn't accept this token, or it can't read the repository.", type: "value_error" }] },
          { status: 422 },
        );
      }),
    );
    const { user } = render();
    const access = await within(await section()).findByRole("form", { name: "GitHub access" });
    await user.type(within(access).getByLabelText("Token"), "not a token");
    await user.click(within(access).getByRole("button", { name: "Save token" }));
    expect(await within(access).findByText(/doesn't look like a GitHub token/)).toBeInTheDocument();
    expect(calls).toBe(0);

    await user.clear(within(access).getByLabelText("Token"));
    await user.type(within(access).getByLabelText("Token"), TOKEN);
    await user.click(within(access).getByRole("button", { name: "Save token" }));
    expect(await within(access).findByText("GitHub didn't accept this token, or it can't read the repository.")).toBeInTheDocument();
    expect(within(access).getByLabelText("Token")).toHaveAttribute("aria-invalid", "true");
  });
});

describe("localInputToUtc", () => {
  it("reads a datetime-local value in this browser's zone", () => {
    expect(localInputToUtc("2026-11-07T03:30")).toBe(new Date(2026, 10, 7, 3, 30).toISOString());
    expect(localInputToUtc("")).toBeNull();
    expect(localInputToUtc("tomorrow")).toBeNull();
  });
});

describe("What's new", () => {
  const LONG = "### Added\n\n" + Array.from({ length: 30 }, (_, i) => `- Change number ${i + 1}.`).join("\n");
  const THREE: UpdatesView = {
    ...AVAILABLE,
    latest: "1.7.0",
    notes: [
      { version: "1.7.0", date: "2026-12-20", body: LONG },
      { version: "1.6.0", date: "2026-12-01", body: "### Fixed\n\n- **Calls** no longer drop." },
      { version: "1.5.0", date: "2026-11-20", body: "Updates from the dashboard." },
    ],
  };

  /** jsdom has no layout: say how tall the preview's content is against the box's 160px. */
  function contentHeight(px: number) {
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(160);
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(px);
  }

  const preview = () => screen.findByTestId("whats-new-preview");

  it("keeps long notes to a fixed height, faded, with a button that counts the releases", async () => {
    contentHeight(900);
    mockUpdates(() => THREE);
    render();
    const box = await preview();
    expect(box).toHaveClass("h-40", "overflow-hidden");
    expect(box).toHaveAttribute("data-cut");
    expect(within(box).getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Keevah 1.7.0", "Keevah 1.6.0", "Keevah 1.5.0"]);
    expect(await screen.findByRole("button", { name: "View release notes (3 releases)" })).toBeInTheDocument();
  });

  it("says just View release notes when one release is waiting", async () => {
    contentHeight(900);
    mockUpdates(() => ({ ...AVAILABLE, notes: [{ ...THREE.notes[0]!, version: "1.5.0" }] }));
    render();
    expect(await screen.findByRole("button", { name: "View release notes" })).toBeInTheDocument();
  });

  it("shows short notes in full, with no fade and no button", async () => {
    contentHeight(120);
    mockUpdates(() => AVAILABLE);
    render();
    const box = await preview();
    expect(box).not.toHaveAttribute("data-cut");
    expect(within(box).getByRole("article", { name: "Keevah 1.5.0" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /View release notes/ })).not.toBeInTheDocument();
  });

  it("opens every release, newest first, in a dialog that Esc closes, giving focus back", async () => {
    contentHeight(900);
    mockUpdates(() => THREE);
    const { user } = render();
    const open = await screen.findByRole("button", { name: "View release notes (3 releases)" });
    await user.click(open);

    const dialog = await screen.findByRole("dialog", { name: "What's new in Keevah 1.7.0" });
    expect(dialog).toHaveAccessibleDescription("Keevah 1.4.0 (installed) → Keevah 1.7.0");
    const body = within(dialog).getByRole("region", { name: "Release notes" });
    expect(body).toHaveClass("overflow-y-auto");
    const releases = within(body).getAllByRole("article");
    expect(releases.map((a) => a.getAttribute("aria-label"))).toEqual(["Keevah 1.7.0", "Keevah 1.6.0", "Keevah 1.5.0"]);
    expect(releases[0]).toHaveTextContent("2026-12-20");
    expect(within(releases[0]!).getAllByRole("listitem")).toHaveLength(30);
    expect(within(releases[1]!).getByText("Calls").tagName).toBe("STRONG");
    expect(within(releases[0]!).getByRole("heading", { level: 3 })).toHaveTextContent("Keevah 1.7.0 · 2026-12-20");

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(open).toHaveFocus());

    for (const which of [0, 1]) {
      // the X in the corner, then Close in the footer
      await user.click(open);
      await user.click(within(await screen.findByRole("dialog")).getAllByRole("button", { name: "Close" })[which]!);
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      await waitFor(() => expect(open).toHaveFocus());
    }

    await user.click(open); // and a click outside it
    await screen.findByRole("dialog");
    await user.click(document.querySelector<HTMLElement>("[data-slot=dialog-overlay]")!);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(open).toHaveFocus());
  });

  it("Update now from the release notes asks for the password on top, and Cancel comes back to the notes", async () => {
    contentHeight(900);
    const { posts } = mockUpdates(() => THREE);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "View release notes (3 releases)" }));
    const notes = await screen.findByRole("dialog", { name: "What's new in Keevah 1.7.0" });

    await user.click(within(notes).getByRole("button", { name: "Update now" }));
    const confirm = await screen.findByRole("dialog", { name: "Update to Keevah 1.7.0 now?" });
    await user.click(within(confirm).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Update to Keevah 1.7.0 now?" })).not.toBeInTheDocument());
    const back = screen.getByRole("dialog", { name: "What's new in Keevah 1.7.0" });
    await waitFor(() => expect(within(back).getByRole("button", { name: "Update now" })).toHaveFocus());

    await user.click(within(back).getByRole("button", { name: "Update now" }));
    const again = await screen.findByRole("dialog", { name: "Update to Keevah 1.7.0 now?" });
    await user.type(within(again).getByLabelText("Current password"), "pw");
    await user.click(within(again).getByRole("button", { name: "Update now" }));
    expect(await screen.findByText(/Updating to Keevah 1.5.0. The dashboard is unavailable/)).toBeInTheDocument();
    expect(posts).toEqual([{ current_password: "pw", backup: "location" }]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("Schedule from the release notes opens the schedule dialog", async () => {
    contentHeight(900);
    mockUpdates(() => THREE);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "View release notes (3 releases)" }));
    const notes = await screen.findByRole("dialog", { name: "What's new in Keevah 1.7.0" });
    await user.click(within(notes).getByRole("button", { name: "Schedule" }));
    expect(await screen.findByRole("dialog", { name: "Schedule the update to Keevah 1.7.0" })).toBeInTheDocument();
  });
});
