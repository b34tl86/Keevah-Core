import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { UpdatesView, VersionsView } from "./api";
import { VersionPage } from "./VersionPage";

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

const IDLE: UpdatesView = {
  available: true,
  installed: "1.6.0",
  check: null,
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

const VERSIONS: VersionsView = {
  available: true,
  installed: "1.6.0",
  installed_at: "2026-11-04T10:00:00",
  targets: [
    {
      version: "1.5.0",
      installed_at: "2026-11-01T10:00:00",
      by: "Sam Super",
      compatible: true,
      reason: null,
      backup: { name: "keevah-backup-20261104T095900Z.tar.gz.age", label: "Before update to 1.6.0", at: "2026-11-04T09:59:00" },
      calls_since: 12,
    },
    { version: "1.4.0", installed_at: null, by: null, compatible: false, reason: "The calls table changed.", backup: null, calls_since: null },
  ],
  auto_rollback: false,
  restore_helper: true,
  releases_url: "https://github.com/b34tl86/Keevah-Core/releases",
};

function mock(versions: VersionsView = VERSIONS) {
  const rollbacks: unknown[] = [];
  const autos: unknown[] = [];
  server.use(
    http.get("/api/system/updates", () => HttpResponse.json(IDLE)),
    http.get("/api/system/updates/versions", () => HttpResponse.json(versions)),
    http.post("/api/system/updates/rollback", async ({ request }) => {
      const body = (await request.json()) as { key?: string };
      rollbacks.push(body);
      if (body.key === "AGE-SECRET-KEY-1WRONG") {
        return HttpResponse.json({ detail: [{ loc: ["body", "key"], msg: "That key doesn't open this backup.", type: "value_error" }] }, { status: 422 });
      }
      return HttpResponse.json(
        { ...IDLE, preparing: { version: "1.5.0", step: "waiting", error: null, at: "2026-11-05T12:00:00", backup: null, action: "rollback" } },
        { status: 202 },
      );
    }),
    http.put("/api/system/updates/auto-rollback", async ({ request }) => {
      const body = (await request.json()) as { enabled: boolean };
      autos.push(body);
      return HttpResponse.json({ ...versions, auto_rollback: body.enabled });
    }),
  );
  return { rollbacks, autos };
}

const render = () => renderPage(<VersionPage />, { path: "/settings/version", me: superMe });

describe("VersionPage", () => {
  it("lists the installed version and the earlier ones", async () => {
    mock();
    render();
    expect(await screen.findByText("Keevah 1.5.0")).toBeInTheDocument();
    expect(screen.getByText(/by Sam Super/)).toBeInTheDocument();
    expect(screen.getByText(/Installed before updates were recorded/)).toBeInTheDocument();
    expect(screen.getByText(/Can go back only by restoring the backup/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Roll back/ })).toHaveLength(2);
  });

  it("rolls back keeping today's data, by default", async () => {
    const { rollbacks } = mock();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Roll back to Keevah 1.5.0" }));
    const dialog = await screen.findByRole("dialog", { name: "Roll back to Keevah 1.5.0?" });
    expect(dialog).toHaveTextContent("calls that start meanwhile go to the fallback extension");
    expect(within(dialog).getByRole("radio", { name: /Keep today's data/ })).toBeChecked();
    expect(dialog).toHaveTextContent("12 calls and every other change since");
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Roll back to 1.5.0" }));
    await waitFor(() => expect(rollbacks).toEqual([{ version: "1.5.0", data: "keep", current_password: "pw" }]));
  });

  it("restoring the backup needs its private key, and shows the key's refusal", async () => {
    const { rollbacks } = mock();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Roll back to Keevah 1.5.0" }));
    const dialog = await screen.findByRole("dialog", { name: "Roll back to Keevah 1.5.0?" });
    await user.click(within(dialog).getByRole("radio", { name: /Restore the backup taken before the update/ }));
    await user.type(within(dialog).getByLabelText("Current password"), "pw");
    await user.click(within(dialog).getByRole("button", { name: "Roll back to 1.5.0" }));
    expect(await within(dialog).findByText("Paste the private key; it starts with AGE-SECRET-KEY-1.")).toBeInTheDocument();
    expect(rollbacks).toHaveLength(0);

    await user.type(within(dialog).getByLabelText("The backup's private key"), "AGE-SECRET-KEY-1WRONG");
    await user.click(within(dialog).getByRole("button", { name: "Roll back to 1.5.0" }));
    expect(await within(dialog).findByText("That key doesn't open this backup.")).toBeInTheDocument();
  });

  it("a version that can't run on today's data without a backup can't be rolled back to here", async () => {
    mock();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Roll back to Keevah 1.4.0" }));
    const dialog = await screen.findByRole("dialog", { name: "Roll back to Keevah 1.4.0?" });
    expect(dialog).toHaveTextContent("The calls table changed.");
    expect(dialog).toHaveTextContent("No backup was taken before that update");
    expect(within(dialog).queryByRole("button", { name: /Roll back to 1.4.0/ })).not.toBeInTheDocument();
  });

  it("turns automatic rollback on", async () => {
    const { autos } = mock();
    const { user } = render();
    await user.click(await screen.findByRole("checkbox", { name: /Roll back by itself/ }));
    await waitFor(() => expect(autos).toEqual([{ enabled: true }]));
  });

  it("without the installer's updater, says to install the previous package", async () => {
    mock({ ...VERSIONS, available: false, targets: [] });
    render();
    expect(await screen.findByText(/rolled back the same way: install the/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Keevah releases" })).toHaveAttribute("href", VERSIONS.releases_url);
  });
});
