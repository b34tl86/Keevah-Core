// The Reports page's Downloads: the large downloads prepared in the background, each with its state and, once ready, a Download button.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
import { useState } from "react";
import { useUser } from "@/auth/auth";
import { StateWord } from "@/components/common/badges";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { can } from "@/lib/capabilities";
import { errorMessage } from "@/lib/errors";
import { formatDateTime } from "@/lib/format";
import { downloadExport, downloadsQuery, reportKeys } from "./api";
import type { ExportJob, ExportStatus } from "./types";

const FORMAT_LABELS = { pdf: "PDF", xlsx: "Excel", csv: "CSV" } as const;
const STATES: Record<ExportStatus, { tone: "progress" | "success" | "danger" | "neutral"; word: string }> = {
  preparing: { tone: "progress", word: "Preparing…" },
  ready: { tone: "success", word: "Ready" },
  failed: { tone: "danger", word: "Failed" },
  expired: { tone: "neutral", word: "Expired" },
};

function DownloadRow({ job }: { job: ExportJob }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: () => downloadExport(job),
    // A file that has gone since the list was drawn (expired, access changed): show the list as it is now.
    onError: () => void queryClient.invalidateQueries({ queryKey: reportKeys.exportsAll }),
  });
  const state = STATES[job.status];
  return (
    <li className="space-y-1 px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-56 space-y-0.5">
          <p className="font-medium wrap-anywhere">{`${job.title} · ${FORMAT_LABELS[job.format]}`}</p>
          <p className="text-sm text-muted-foreground">
            {`${job.rows.toLocaleString("en-US")} rows · asked for ${formatDateTime(job.created_at)}${job.truncated ? ", stopped at the limit" : ""}`}
          </p>
        </div>
        <div className="space-y-0.5 sm:text-right">
          <StateWord tone={state.tone} className="text-sm">
            {state.word}
          </StateWord>
          {job.status === "failed" && job.error && <p role="status" className="text-sm text-muted-foreground wrap-anywhere">{job.error}</p>}
        </div>
        {job.status === "ready" && (
          <Button variant="outline" size="sm" disabled={save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <DownloadIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {save.isPending ? "Downloading…" : "Download"}
          </Button>
        )}
      </div>
      {save.isError && (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(save.error)}
        </p>
      )}
    </li>
  );
}

function Downloads({ tenantId }: { tenantId: number }) {
  const [since] = useState<{ current: number | null }>(() => ({ current: null })); // the back-off count, per mounted list
  const downloads = useQuery(downloadsQuery(tenantId, since));
  return (
    <section
      id="downloads"
      aria-labelledby="downloads-heading"
      tabIndex={-1}
      className="scroll-mt-4 space-y-2 outline-none"
    >
      <div className="space-y-0.5">
        <h2 id="downloads-heading" className="text-base font-semibold">
          Downloads
        </h2>
        <p className="text-sm text-muted-foreground">Downloads of 5,000 rows or more are prepared here. Each is kept for 24 hours.</p>
      </div>
      {downloads.isPending ? (
        <div aria-hidden="true" className="divide-y divide-board-rule rounded-md border bg-card">
          {[0, 1].map((i) => (
            <div key={i} className="space-y-2 px-4 py-3">
              <Skeleton className="h-4 w-40 max-w-full" />
              <Skeleton className="h-3 w-72 max-w-full" />
            </div>
          ))}
        </div>
      ) : downloads.isError ? (
        <ErrorState error={downloads.error} title="Couldn't load your downloads" onRetry={() => void downloads.refetch()} />
      ) : downloads.data.length === 0 ? (
        <p className="rounded-md border bg-card px-4 py-3 text-sm text-muted-foreground">Nothing here yet.</p>
      ) : (
        <ul aria-label="Downloads" className="divide-y divide-board-rule overflow-hidden rounded-md border bg-card">
          {downloads.data.map((job) => (
            <DownloadRow key={job.id} job={job} />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Shown to someone in an organisation who may download; an operator on all organisations has none of their own. */
export function DownloadsList() {
  const me = useUser();
  if (!me.active || !can(me, "reports.export")) return null;
  return <Downloads tenantId={me.active.tenant_id} />;
}
