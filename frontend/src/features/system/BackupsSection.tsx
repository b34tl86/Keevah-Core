// System page → Backups: the last run, the copies kept and the next nightly run, with Back up now (BackUpNow.tsx:
// a dialog with what to include, where it goes, a label and Keep). A run started here, one a 409 says is already
// running, or one the status says is running, is followed: the page asks every few seconds and shows its step and
// size so far until the last backup changes, then announces how it went.
import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { StateWord } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTimeWithZone, formatSize } from "@/lib/format";
import type { BackupStatus } from "@/types/api";
import { BackUpNowPanel } from "./BackUpNow";
import { useBackUpNow } from "./use-back-up-now";
import { InfoTip } from "@/components/common/InfoTip";

export function BackupsSection() {
  const now = useBackUpNow();
  const { backups, notice } = now;
  const last = backups.data?.last ?? null;

  return (
    <Section
      id="backups"
      title="Backups"
      info="The database, the knowledge files and the server's settings, encrypted and saved on a schedule. Where they go, when, and who hears how it went are in Settings → Backups."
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
          <div className="border-t pt-4">
            <BackUpNowPanel
              now={now}
              caption={
                <>
                  One every 10 minutes.{" "}
                  <InfoTip label="Back up now">
                    Besides the scheduled ones: everything or one organisation, saved or downloaded.
                  </InfoTip>
                </>
              }
              stale={backups.isError && <CouldntRefresh />}
            />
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
