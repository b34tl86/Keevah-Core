// System page → Backups: the last run, the copies kept and the next nightly run, with "Back up now". The API only
// says a backup has started (202), so a run started here, or one a 409 says is already running, is followed: the
// page asks every few seconds until the last backup changes, then announces how it went.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { StateWord } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import { formatDateTimeWithZone, formatSize } from "@/lib/format";
import type { BackupRun, BackupStatus } from "@/types/api";
import { backupsQuery, systemApi, systemKeys } from "./api";

const FOLLOW_EVERY_MS = 3_000;
/** Longer than any backup should take; after it the page stops asking (the server may have restarted mid-run). */
const FOLLOW_FOR_MS = 15 * 60_000;
/** The API refuses a second "Back up now" within 10 minutes, a 409 included. */
const AGAIN_LATER = "You can start another backup in a few minutes.";

type Notice =
  /** Waiting for a run to report. `since` is the last backup's time when it was asked for; `found`: a 409's. */
  | { kind: "following"; since: string | null; found: boolean }
  | { kind: "done"; run: BackupRun }
  | { kind: "no_result" };

export function BackupsSection() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const following = notice?.kind === "following" ? notice : null;
  const backups = useQuery({ ...backupsQuery(), refetchInterval: following ? FOLLOW_EVERY_MS : false });
  const last = backups.data?.last ?? null;

  // The followed run has reported: the last backup is no longer the one shown when it was asked for.
  if (following && last && last.at !== following.since) setNotice({ kind: "done", run: last });

  useEffect(() => {
    if (!following) return;
    const timer = setTimeout(() => setNotice({ kind: "no_result" }), FOLLOW_FOR_MS);
    return () => clearTimeout(timer);
  }, [following]);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: systemKeys.backups });
  const run = useMutation({
    mutationFn: (_since: string | null) => systemApi.runBackup(),
    meta: { handlesErrors: true },
    onSuccess: (_started, since) => {
      setNotice({ kind: "following", since, found: false });
      refresh();
    },
    onError: (err, since) => {
      refresh();
      // One already running (the nightly run, another super admin): follow that one instead.
      if (isStatus(err, 409) && /running/i.test(errorMessage(err))) {
        setNotice({ kind: "following", since, found: true });
        return;
      }
      setError(isStatus(err, 429) ? AGAIN_LATER : errorMessage(err));
    },
  });
  const busy = run.isPending || following !== null;

  const backUpNow = () => {
    if (busy) return; // one at a time; the button says so with aria-disabled
    setNotice(null);
    setError(null);
    run.mutate(last?.at ?? null);
  };

  return (
    <Section
      id="backups"
      title="Backups"
      description="The database, the knowledge files and the server's settings, encrypted and saved on a schedule. Where they go, when, and who hears how it went are in Settings → Backups."
      action={
        <Button asChild variant="outline" size="sm">
          <Link to="/settings/backups">Backup settings</Link>
        </Button>
      }
    >
      {/* An error takes the section only while there's nothing to show: one failed refresh (a poll while
          following a run, say) keeps the last figures, with a line saying they may be out of date. */}
      {!backups.data ? (
        backups.isError ? (
          <ErrorState error={backups.error} title="Couldn't load the backups" onRetry={() => void backups.refetch()} />
        ) : (
          <Skeleton className="h-24" aria-hidden="true" />
        )
      ) : !backups.data.configured ? (
        <NotSetUp stale={backups.isError} />
      ) : (
        <div className="space-y-4">
          <Facts status={backups.data} />
          {/* Once, in the announcement below, while that's the run just announced. */}
          {last?.detail && !(notice?.kind === "done" && notice.run.at === last.at) && (
            <p className="text-sm break-words text-muted-foreground">{last.detail}</p>
          )}
          <div className="space-y-2 border-t pt-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <Button
                variant="outline"
                onClick={backUpNow}
                aria-disabled={busy || undefined}
                className={cn(busy && "cursor-not-allowed opacity-50 hover:bg-background dark:hover:bg-input/30")}
              >
                {run.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                Back up now
              </Button>
              <p className="text-sm text-muted-foreground">Besides the scheduled ones. A backup can be started every 10 minutes.</p>
            </div>
            {/* Announced as it changes: started, then how it went. */}
            <div role="status" className="space-y-1 text-sm">
              {run.isPending && <span className="sr-only">Starting a backup…</span>}
              {notice && <NoticeLines notice={notice} />}
              {backups.isError && <CouldntRefresh />}
            </div>
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
          </div>
        </div>
      )}
    </Section>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="font-medium tabular-nums">{children}</dd>
    </div>
  );
}

function Facts({ status }: { status: BackupStatus }) {
  const { last } = status;
  return (
    <dl className="grid gap-x-6 gap-y-4 text-sm @md:grid-cols-2 @3xl:grid-cols-3">
      <Fact term="Last backup">{last ? <time dateTime={last.at}>{formatDateTimeWithZone(last.at)}</time> : "None yet"}</Fact>
      {last && (
        <Fact term="Result">
          {last.ok ? <StateWord tone="success">Succeeded</StateWord> : <StateWord tone="danger">Failed</StateWord>}
        </Fact>
      )}
      {last?.ok && last.size_bytes !== null && <Fact term="Size">{formatSize(last.size_bytes)}</Fact>}
      <Fact term="Copies kept">
        {status.keep !== null ? `${status.copies} (up to ${status.keep})` : `${status.copies} (for ${status.keep_days ?? "?"} days)`}
      </Fact>
      <Fact term="Next backup">
        {status.next_run_at ? <time dateTime={status.next_run_at}>{formatDateTimeWithZone(status.next_run_at)}</time> : "—"}
      </Fact>
    </dl>
  );
}

function NoticeLines({ notice }: { notice: Notice }) {
  if (notice.kind === "following") {
    return (
      <p className="flex flex-wrap items-center gap-x-2">
        <StateWord tone="progress">{notice.found ? "A backup is already running." : "Backing up…"}</StateWord>
        <span className="text-muted-foreground">Its result shows here when it's done.</span>
      </p>
    );
  }
  if (notice.kind === "no_result") {
    return (
      <p className="flex flex-wrap items-center gap-x-2">
        <StateWord tone="warning">No result after 15 minutes.</StateWord>
        <span className="text-muted-foreground">It may still be running: reload this page later, or check the server log.</span>
      </p>
    );
  }
  return (
    <>
      <p>
        {notice.run.ok ? <StateWord tone="success">Backup finished</StateWord> : <StateWord tone="danger">Backup failed</StateWord>}
      </p>
      {notice.run.detail && <p className="pl-3.5 break-words text-muted-foreground">{notice.run.detail}</p>}
    </>
  );
}

/** The last request failed, but earlier figures are on screen: they stay, with this beside them. */
function CouldntRefresh({ className }: { className?: string }) {
  return (
    <p className={cn("flex flex-wrap items-center gap-x-2", className)}>
      <StateWord tone="warning">Couldn't refresh</StateWord>
      <span className="text-muted-foreground">What's shown may be out of date.</span>
    </p>
  );
}

/** Nothing to press until it's set up: the API would only refuse. */
function NotSetUp({ stale }: { stale: boolean }) {
  return (
    <>
      <div className="max-w-[65ch] space-y-2 text-sm">
        <p>
          <StateWord tone="neutral">Not set up</StateWord>
        </p>
        <p>
          Choose where backups go (a folder, a network share or cloud storage) and the public age key they're
          encrypted to in <Link to="/settings/backups" className="font-medium underline underline-offset-4">Settings → Backups</Link>.
        </p>
        <p className="text-muted-foreground">
          Make the key pair on another computer and keep the private key off the server, in a password manager and on
          paper: it's the one thing a restore needs. .env.example has the steps.
        </p>
      </div>
      {/* Outside the stack above, so it takes no room while empty. */}
      <div role="status" className="text-sm">
        {stale && <CouldntRefresh className="mt-3" />}
      </div>
    </>
  );
}
