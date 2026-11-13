import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { BackupSettings, BackupSettingsUpdate, RestoreState } from "@/features/system/api";
import { BackupsPage } from "./BackupsPage";

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

const SMB: BackupSettings = {
  location: { kind: "smb", server: "nas.local", port: 445, share: "backups", folder: "keevah", username: "keevah", has_password: true },
  age_recipient: "age1qyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqs3290gq",
  schedule: { every: "day", at: "02:30", weekday: 0, monthday: 1, time_zone: "" },
  keep: { by: "count", count: 14, days: 30 },
  notify: { to: [], failures_only: true },
  source: "dashboard",
  configured: true,
};

const RESTORE: RestoreState = { helper: "linux", staged: null, pending: false, last: null, max_upload_bytes: 1e10, chunk_bytes: 8e6 };

function mockPage({ settings = SMB, restore = RESTORE }: { settings?: BackupSettings; restore?: RestoreState } = {}) {
  const sent: { saved: BackupSettingsUpdate[]; tested: unknown[]; copies: number; checks: unknown[]; restores: unknown[] } = {
    saved: [],
    tested: [],
    copies: 0,
    checks: [],
    restores: [],
  };
  let restoreState = restore;
  server.use(
    http.get("/api/system/backups/settings", () => HttpResponse.json(settings)),
    http.get("/api/system/backups", () =>
      HttpResponse.json({ configured: true, last: null, next_run_at: null, keep: 14, copies: 2, copy: null }),
    ),
    http.get("/api/system/backups/list", () =>
      HttpResponse.json({
        location: "the share \\\\nas.local\\backups\\keevah",
        error: null,
        items: [
          { name: "keevah-backup-20261109T023000Z.tar.gz.age", at: "2026-11-09T02:30:00", size_bytes: 12_000_000, ok: true, trigger: "nightly" },
          { name: null, at: "2026-11-08T02:30:00", size_bytes: null, ok: false, trigger: "nightly", detail: "The share was unreachable." },
        ],
      }),
    ),
    http.get("/api/system/backups/restore", () => HttpResponse.json(restoreState)),
    http.put("/api/system/backups/settings", async ({ request }) => {
      const body = (await request.json()) as BackupSettingsUpdate;
      sent.saved.push(body);
      return HttpResponse.json({ settings, moved_from: { location: "the backup folder /srv/old", copies: 3 } });
    }),
    http.post("/api/system/backups/test-location", async ({ request }) => {
      sent.tested.push(await request.json());
      return HttpResponse.json({ ok: true, detail: "Keevah can reach and write to the share, 1.0 TB free.", free_bytes: 1e12, needed_bytes: 1e8 });
    }),
    http.post("/api/system/backups/copy", () => {
      sent.copies += 1;
      return HttpResponse.json({ started: true }, { status: 202 });
    }),
    http.post("/api/system/backups/restore/check", async ({ request }) => {
      sent.checks.push(await request.json());
      restoreState = {
        ...restoreState,
        staged: {
          created_at: "2026-11-09T02:30:00",
          app_version: "1.13.0",
          edition: "Self-hosted",
          server_id: "srv_aaaaaaaaaaaaaaaaaaaaaaaa",
          same_server: false,
          files: 12,
          knowledge_files: 3,
          secrets: "left behind",
        },
      };
      return HttpResponse.json(restoreState.staged);
    }),
    http.post("/api/system/backups/restore", async ({ request }) => {
      sent.restores.push(await request.json());
      restoreState = { ...restoreState, staged: null, pending: true };
      return HttpResponse.json({ id: "0123456789abcdef" }, { status: 202 });
    }),
  );
  return sent;
}

describe("BackupsPage", () => {
  it("shows a saved secret only as Saved, keeps it unless changed, and tests the location", async () => {
    const sent = mockPage();
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });

    expect(await screen.findByLabelText("Server")).toHaveValue("nas.local");
    expect(screen.getByRole("radio", { name: "Network share" })).toBeChecked();
    expect(within(screen.getByRole("region", { name: "Where backups go" })).getByText("Saved")).toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/1.0 TB free/)).toBeInTheDocument();
    expect(sent.tested).toEqual([
      { location: { kind: "smb", server: "nas.local", port: 445, share: "backups", folder: "keevah", username: "keevah" } },
    ]);

    await user.clear(screen.getByLabelText("Folder in the share"));
    await user.type(screen.getByLabelText("Folder in the share"), "nightly");
    await user.click(screen.getByRole("button", { name: "Save backup settings" }));
    await waitFor(() => expect(sent.saved).toHaveLength(1));
    expect(sent.saved[0]!.location).toEqual({ kind: "smb", server: "nas.local", port: 445, share: "backups", folder: "nightly", username: "keevah" });

    await user.click(await screen.findByRole("button", { name: "Copy the existing 3 backups there" }));
    await waitFor(() => expect(sent.copies).toBe(1));
  });

  it("Change opens an empty password field that is sent; the kind switch shows its fields", async () => {
    const sent = mockPage();
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });

    await user.click(await screen.findByRole("button", { name: "Change" }));
    await user.type(screen.getByLabelText("Password"), "new-secret");
    await user.click(screen.getByRole("radio", { name: "Monthly" }));
    await user.selectOptions(screen.getByLabelText("On day"), "15");
    await user.type(screen.getByLabelText("Email addresses"), "ops@example.com, boss@example.com");
    await user.click(screen.getByRole("button", { name: "Save backup settings" }));
    await waitFor(() => expect(sent.saved).toHaveLength(1));
    expect(sent.saved[0]!.location).toMatchObject({ kind: "smb", password: "new-secret" });
    expect(sent.saved[0]!.schedule).toMatchObject({ every: "month", monthday: 15 });
    expect(sent.saved[0]!.notify).toEqual({ to: ["ops@example.com", "boss@example.com"], failures_only: true });

    await user.click(screen.getByRole("radio", { name: "Cloud storage" }));
    expect(screen.getByLabelText("Bucket")).toBeInTheDocument();
    expect(screen.getByLabelText("Secret key")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Folder" }));
    expect(screen.getByLabelText("Folder on this server")).toBeInTheDocument();
  });

  it("refuses an email that isn't one, before sending", async () => {
    const sent = mockPage();
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    await user.type(await screen.findByLabelText("Email addresses"), "not-an-email");
    await user.click(screen.getByRole("button", { name: "Save backup settings" }));
    expect(await screen.findByText("not-an-email isn't an email address.")).toBeInTheDocument();
    expect(sent.saved).toEqual([]);
  });

  it("restores a listed backup: key, check, password, confirm, then follows it", async () => {
    const sent = mockPage();
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });

    const list = await screen.findByRole("region", { name: "Backups" });
    expect(await within(list).findByText("Failed")).toBeInTheDocument();
    expect(within(list).getByText("The share was unreachable.")).toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "Restore…" }));

    const restore = screen.getByRole("region", { name: "Restore" });
    await user.type(within(restore).getByLabelText("Private key"), "AGE-SECRET-KEY-1EXAMPLE");
    await user.click(within(restore).getByRole("button", { name: "Check backup" }));
    expect(await within(restore).findByText("Another server")).toBeInTheDocument();
    expect(sent.checks).toEqual([{ backup: "keevah-backup-20261109T023000Z.tar.gz.age", key: "AGE-SECRET-KEY-1EXAMPLE" }]);
    expect(restore).toHaveTextContent(/re-enter the Gemini key/);

    await user.type(within(restore).getByLabelText("Current password"), "C0rrect!Horse99");
    await user.click(within(restore).getByRole("button", { name: "Restore this backup…" }));
    await user.click(await screen.findByRole("button", { name: "Restore" }));
    expect(await within(restore).findByText("Restoring…")).toBeInTheDocument();
    expect(sent.restores).toEqual([{ current_password: "C0rrect!Horse99" }]);
  });

  it("marks manual and kept backups, filters them, keeps and unpins, and links each download", async () => {
    mockPage();
    const pins: string[] = [];
    let kept = true;
    const MANUAL = "keevah-org-harbourline-20261110T091500Z.tar.gz.age";
    server.use(
      http.get("/api/system/backups/list", () =>
        HttpResponse.json({
          location: "the backup folder /srv/backups",
          error: null,
          kept: kept ? 1 : 0,
          kept_max: 10,
          items: [
            {
              name: MANUAL, at: "2026-11-10T09:15:00", size_bytes: 2_000_000, ok: true, trigger: "requested", manual: true,
              label: "Before moving to the new server", by: "Rana", kept, scope: "organisation", organisation: "Harbourline",
              sha256: "cd".repeat(32),
            },
            {
              name: "keevah-backup-20261109T023000Z.tar.gz.age", at: "2026-11-09T02:30:00", size_bytes: 12_000_000, ok: true,
              trigger: "nightly", manual: false, label: null, by: null, kept: false, scope: "everything", organisation: null, sha256: null,
            },
          ],
        }),
      ),
      http.put("/api/system/backups/archives/:name/keep", ({ params }) => {
        pins.push(`keep ${String(params.name)}`);
        return HttpResponse.json({ detail: "10 backups are kept already, the most there can be. Unpin one you no longer need, then try again." }, { status: 409 });
      }),
      http.delete("/api/system/backups/archives/:name/keep", ({ params }) => {
        pins.push(`unpin ${String(params.name)}`);
        kept = false;
        return HttpResponse.json({ kept: false });
      }),
    );
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });

    const list = await screen.findByRole("region", { name: "Backups" });
    // Back up now heads the list of backups, in the same card.
    expect(await within(list).findByRole("button", { name: "Back up now" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Back up now" })).not.toBeInTheDocument();
    const manual = (await within(list).findByText("“Before moving to the new server”")).closest("li")!;
    expect(manual).toHaveTextContent("Manual");
    expect(manual).toHaveTextContent("by Rana");
    expect(manual).toHaveTextContent("Harbourline only");
    expect(manual).toHaveTextContent("Kept");
    expect(manual).toHaveTextContent(`SHA-256 ${"cd".repeat(32)}`);
    expect(within(manual).getByRole("link", { name: /Download/ })).toHaveAttribute(
      "href",
      `/api/system/backups/archives/${MANUAL}/download`,
    );
    // A backup of one organisation can't be restored on its own.
    expect(within(manual).queryByRole("button", { name: "Restore…" })).not.toBeInTheDocument();
    expect(list).toHaveTextContent("1 of 10 kept out of automatic clean-up.");

    await user.click(within(list).getByRole("radio", { name: "Scheduled" }));
    expect(within(list).queryByText("“Before moving to the new server”")).not.toBeInTheDocument();
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    await user.click(within(list).getByRole("radio", { name: "Kept" }));
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    await user.click(within(list).getByRole("radio", { name: "All" }));

    const nightly = within(list).getByText("Scheduled", { selector: "span" }).closest("li")!;
    await user.click(within(nightly).getByRole("button", { name: /^Keep the backup/ }));
    expect(await within(list).findByRole("alert")).toHaveTextContent("Unpin one you no longer need");

    await user.click(within(list).getByRole("button", { name: /^Unpin the backup/ }));
    await waitFor(() => expect(pins).toEqual([
      "keep keevah-backup-20261109T023000Z.tar.gz.age",
      `unpin ${MANUAL}`,
    ]));
    await user.click(within(list).getByRole("radio", { name: "Kept" }));
    expect(await within(list).findByText("No kept backups. Keep one to leave it out of automatic clean-up.")).toBeInTheDocument();
  });

  it("without a restore helper, says how to restore by hand", async () => {
    mockPage({ restore: { ...RESTORE, helper: null } });
    renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    const restore = await screen.findByRole("region", { name: "Restore" });
    expect(await within(restore).findByText(/wasn't set up with the installer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore…" })).not.toBeInTheDocument();
  });
});

describe("BackupsPage: choosing a folder (#24)", () => {
  const FOLDER: BackupSettings = { ...SMB, location: { kind: "folder", path: "/var/backups/keevah" } };
  const MISSING = {
    ok: false,
    detail: "The backup folder /var/backups/keevah doesn't exist. Keevah can create it for you (Create folder), or create it by hand.",
    free_bytes: null,
    needed_bytes: null,
    code: "folder_missing",
    can_create: true,
    warning: null,
  };
  const PASSED = { ok: true, detail: "Keevah can reach and write to the backup folder /var/backups/keevah, 50 GB free.", free_bytes: 5e10, needed_bytes: 1e8, code: null, can_create: false, warning: null };

  function mockFolder(results: object[], create: () => Response = () => HttpResponse.json({ created: true, path: "/var/backups/keevah" })) {
    const sent = mockPage({ settings: FOLDER });
    const created: unknown[] = [];
    let tests = 0;
    server.use(
      http.post("/api/system/backups/test-location", async ({ request }) => {
        sent.tested.push(await request.json());
        return HttpResponse.json(results[Math.min(tests++, results.length - 1)]);
      }),
      http.post("/api/system/backups/create-folder", async ({ request }) => {
        created.push(await request.json());
        return create();
      }),
    );
    return { sent, created };
  }

  it("offers Create folder for a missing folder, asks first, creates it and tests again", async () => {
    const { sent, created } = mockFolder([MISSING, PASSED]);
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });

    expect(await screen.findByLabelText("Folder on this server")).toHaveValue("/var/backups/keevah");
    await user.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/Test connection failed: The backup folder \/var\/backups\/keevah doesn't exist/)).toBeInTheDocument();

    // Cancel: nothing is created.
    await user.click(screen.getByRole("button", { name: "Create folder" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Create \/var\/backups\/keevah on the Keevah server for backups\?/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(created).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Create folder" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Create folder" }));
    expect(await screen.findByText(/50 GB free/)).toBeInTheDocument();
    expect(created).toEqual([{ location: { kind: "folder", path: "/var/backups/keevah" } }]);
    expect(sent.tested).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Create folder" })).not.toBeInTheDocument();
  });

  it("offers no Create folder where a NAS should be mounted", async () => {
    mockFolder([
      { ...MISSING, code: "nas_not_mounted", can_create: false, detail: "This looks like a NAS mount point that isn't mounted. Mount the NAS, then test again. (/mnt/nas/keevah)" },
    ]);
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/Mount the NAS, then test again/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create folder" })).not.toBeInTheDocument();
  });

  it("offers no Create folder when Keevah isn't allowed into the folder it would be in", async () => {
    mockFolder([{ ...MISSING, code: "not_allowed", can_create: false, detail: "Keevah isn't allowed into /home/you/Backups." }]);
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/isn't allowed into/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create folder" })).not.toBeInTheDocument();
  });

  it("says why the folder couldn't be created", async () => {
    const { sent } = mockFolder([MISSING], () =>
      HttpResponse.json({ detail: "This looks like a NAS mount point that isn't mounted." }, { status: 409 }),
    );
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    await user.click(await screen.findByRole("button", { name: "Create folder" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Create folder" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't create the folder: This looks like a NAS mount point");
    expect(sent.tested).toHaveLength(1);
  });

  it("warns about a folder open to other users on a test that passed", async () => {
    mockFolder([{ ...PASSED, warning: { code: "open_to_others", detail: "The folder is open to other users on the server. Close it to them: chmod 700 /var/backups/keevah" } }]);
    const { user } = renderPage(<BackupsPage />, { path: "/settings/backups", me: superMe });
    await user.click(await screen.findByRole("button", { name: "Test connection" }));
    expect(await screen.findByText(/50 GB free/)).toBeInTheDocument();
    expect(screen.getByText(/chmod 700 \/var\/backups\/keevah/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create folder" })).not.toBeInTheDocument();
  });
});
