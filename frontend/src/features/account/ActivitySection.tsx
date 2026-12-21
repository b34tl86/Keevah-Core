import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { ToneBadge } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { OUTCOMES } from "@/features/audit/describe";
import { formatDateTime } from "@/lib/format";
import { activityQuery } from "./api";

/** The last few entries show; the rest sit behind "Show all activity". */
const PREVIEW = 3;

export function ActivitySection() {
  const [all, setAll] = useState(false);
  const activity = useQuery(activityQuery());

  return (
    <Section id="activity" title="Recent activity" info="Sign-ins and changes to your account, newest first.">
      <p className="mb-3 text-sm text-muted-foreground">
        Keevah records what you open and change in the dashboard, so your organisation's admins can see it in the Audit log.
      </p>
      {activity.isError ? (
        <ErrorState
          error={activity.error}
          title="Couldn't load your activity"
          onRetry={() => void activity.refetch()}
        />
      ) : activity.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : activity.data.length === 0 ? (
        <p className="text-sm text-muted-foreground">No activity yet.</p>
      ) : (
        <ul aria-label="Recent activity" className="divide-y">
          {(all ? activity.data : activity.data.slice(0, PREVIEW)).map((entry) => {
            // Only a failed or blocked attempt is marked, in a word as well as a colour.
            const outcome = entry.outcome === "success" ? null : OUTCOMES[entry.outcome];
            return (
              <li
                key={entry.id}
                className="flex flex-col gap-1 py-3 text-sm first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
              >
                <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-medium">{entry.summary}</span>
                  {outcome && <ToneBadge tone={outcome.tone}>{outcome.label}</ToneBadge>}
                </div>
                <div className="shrink-0 text-xs text-muted-foreground tabular-nums sm:text-right sm:text-sm">
                  <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
                  {entry.device && ` · ${entry.device}`}
                  {entry.ip && ` · ${entry.ip}`}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {activity.data && activity.data.length > PREVIEW && (
        <Button type="button" variant="link" className="mt-2 h-auto px-0" onClick={() => setAll((v) => !v)}>
          {all ? "Show fewer" : "Show all activity"}
        </Button>
      )}
    </Section>
  );
}
