// Back up now's state, shared by the button, the dialog and the lines on the page (BackUpNow.tsx): the backups
// status, followed every few seconds while a backup runs, and the request that starts one.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { errorMessage, isStatus } from "@/lib/errors";
import type { BackupRun } from "@/types/api";
import { backupKeys, backupsQuery, systemApi, systemKeys, type BackupNowRequest } from "./api";

const FOLLOW_EVERY_MS = 3_000;
/** Longer than any backup should take; after it the page stops asking (the server may have restarted mid-run). */
const FOLLOW_FOR_MS = 15 * 60_000;
/** The API refuses a second "Back up now" within 10 minutes, a 409 included. */
export const AGAIN_LATER = "You can start another backup in a few minutes.";

export type Notice =
  /** Waiting for a run to report. `since` is the last backup's time when it was asked for; `found`: one already
   * running (a 409's, or one the page found). */
  | { kind: "following"; since: string | null; found: boolean }
  | { kind: "done"; run: BackupRun }
  | { kind: "no_result" };

/** The backups status, followed while a backup runs, and Back up now's request. Shared by the button, the dialog
 * and the lines on the page. */
export function useBackUpNow() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<Notice | null>(null);
  const following = notice?.kind === "following" ? notice : null;
  const backups = useQuery({
    ...backupsQuery(),
    refetchInterval: (query) => (following || query.state.data?.running ? FOLLOW_EVERY_MS : false),
  });
  const last = backups.data?.last ?? null;
  const running = backups.data?.running ?? null;

  // The followed run has reported: the last backup is no longer the one shown when it was asked for.
  if (following && last && last.at !== following.since) setNotice({ kind: "done", run: last });
  // One is running that this page didn't start: follow it too.
  else if (running && !following && notice?.kind !== "no_result") setNotice({ kind: "following", since: last?.at ?? null, found: true });

  useEffect(() => {
    if (!following) return;
    const timer = setTimeout(() => setNotice({ kind: "no_result" }), FOLLOW_FOR_MS);
    return () => clearTimeout(timer);
  }, [following]);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: systemKeys.backups, exact: true });
    void queryClient.invalidateQueries({ queryKey: backupKeys.list });
  };
  const run = useMutation({
    mutationFn: ({ body }: { body?: BackupNowRequest; since: string | null }) => systemApi.runBackup(body),
    meta: { handlesErrors: true },
    onSuccess: (_started, { since }) => {
      setNotice({ kind: "following", since, found: false });
      refresh();
    },
    onError: (err, { since }) => {
      refresh();
      // One already running (the nightly run, another super admin): follow that one instead.
      if (isRunning(err)) setNotice({ kind: "following", since, found: true });
    },
  });

  // When a followed run finishes, the list has a new backup in it.
  const done = notice?.kind === "done" ? notice.run.at : null;
  useEffect(() => {
    if (done) void queryClient.invalidateQueries({ queryKey: backupKeys.list });
  }, [done, queryClient]);

  return {
    backups,
    notice,
    running,
    busy: run.isPending || following !== null,
    start: (body?: BackupNowRequest) => run.mutateAsync({ body, since: last?.at ?? null }),
    follow: () => setNotice({ kind: "following", since: last?.at ?? null, found: true }),
    pending: run.isPending,
  };
}

export type BackUpNowState = ReturnType<typeof useBackUpNow>;

export function isRunning(err: unknown) {
  return isStatus(err, 409) && /running/i.test(errorMessage(err));
}
