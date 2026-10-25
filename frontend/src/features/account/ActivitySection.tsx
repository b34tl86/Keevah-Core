import { useQuery } from "@tanstack/react-query";
import { ToneBadge } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { activityQuery, type ActivityEntry } from "./api";

/** A word as well as a colour, so a failed or blocked attempt doesn't rely on colour alone. */
const OUTCOMES: Partial<Record<ActivityEntry["outcome"], { label: string; tone: Tone }>> = {
  failure: { label: "Failed", tone: "danger" },
  denied: { label: "Blocked", tone: "warning" },
};

export function ActivitySection() {
  const activity = useQuery(activityQuery());

  return (
    <Section id="activity" title="Recent activity" description="Sign-ins and changes to your account, newest first.">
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
          {activity.data.map((entry) => {
            const outcome = OUTCOMES[entry.outcome];
            return (
              <li key={entry.id} className="py-3 text-sm first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-medium">{entry.summary}</span>
                  {outcome && <ToneBadge tone={outcome.tone}>{outcome.label}</ToneBadge>}
                </div>
                <div className="text-muted-foreground">
                  <time dateTime={entry.at}>{formatDateTime(entry.at)}</time>
                  {entry.device && ` · ${entry.device}`}
                  {entry.ip && ` · ${entry.ip}`}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}
