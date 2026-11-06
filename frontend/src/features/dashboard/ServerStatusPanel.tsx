import { ArrowRightIcon } from "lucide-react";
import { Link } from "react-router";
import { cn } from "cn";
import type { BoardRow } from "@/features/board/api";
import { useNow } from "@/hooks/use-now";
import { parseUtc, pluralize } from "@/lib/format";
import type { StatusItem, StatusPanel } from "./api";
import { ago } from "./figures";
import { checksToLookAt, failingTelephony, issuesFrom, telephonyOff, type CheckLike } from "./issues";

const STATES: Record<StatusItem["status"], { word: string; dot: string }> = {
  ok: { word: "Working", dot: "bg-tone-success-fg" },
  warning: { word: "Something to look at", dot: "bg-tone-warning-fg" },
  error: { word: "Not working", dot: "bg-tone-danger-fg" },
  not_configured: { word: "Not set up", dot: "bg-muted-foreground" },
};

/**
 * Whether calls are being answered, and each check as a dot and a word. The super admin (`detailed`) also
 * sees each check's detail, what needs fixing across organisations, and a way to System health.
 */
export function ServerStatusPanel({ panel, board, detailed }: { panel: StatusPanel; board?: BoardRow[]; detailed: boolean }) {
  const now = useNow();
  const answering = !failingTelephony(panel.items);
  const off = telephonyOff(panel.items);
  const trouble = checksToLookAt(panel.items);
  const checkedAt = parseUtc(panel.checked_at);
  const seconds = checkedAt ? Math.max(0, Math.round((now - checkedAt.getTime()) / 1000)) : null;
  const overall = [
    !answering ? "Calls aren't being answered" : off ? "Live calls are off on this computer" : "Calls are being answered",
    trouble ? pluralize(trouble, "thing to look at", "things to look at") : null,
    seconds !== null ? `checked ${ago(seconds)}` : null,
  ].filter(Boolean).join(" · ");

  return (
    // The status pill beside the page title links here; the margin keeps the heading clear of the sticky top bar.
    <section id="server-status" aria-labelledby="server-status-title" className="scroll-mt-20 rounded-md border bg-card">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b px-4 py-3">
        <h2 id="server-status-title" className="text-base font-semibold">
          Server status
        </h2>
        <p className={cn("text-sm", !answering ? "text-tone-danger-fg" : off ? "text-muted-foreground" : "text-tone-success-fg")}>{overall}</p>
        {detailed && (
          <Link to="/system" className="ml-auto inline-flex items-center gap-1 text-sm font-medium">
            Open System health
            <ArrowRightIcon className="size-3.5" aria-hidden="true" />
          </Link>
        )}
      </div>
      <ul className="grid sm:grid-cols-2 lg:grid-cols-4">
        {panel.items.map((item) => {
          const state = STATES[item.status];
          return (
            <li key={item.name} className="border-b px-4 py-2.5 text-sm sm:border-r sm:even:border-r-0 lg:even:border-r lg:[&:nth-child(4n)]:border-r-0">
              <p className="font-medium">{item.label}</p>
              <p className="flex items-center gap-2 text-muted-foreground">
                <span aria-hidden="true" className={cn("size-2 shrink-0 rounded-full", state.dot)} />
                <span>{state.word}</span>
              </p>
              {detailed && item.detail && <p className="mt-0.5 text-xs text-muted-foreground">{item.detail}</p>}
            </li>
          );
        })}
      </ul>
      {detailed && (
        <div className="p-4">
          <ThingsToLookAt rows={board ?? []} checks={panel.items} />
        </div>
      )}
    </section>
  );
}

export function ThingsToLookAt({ rows, checks }: { rows: BoardRow[]; checks?: CheckLike[] }) {
  const issues = issuesFrom(rows, checks);
  return (
    <section aria-labelledby="things-title" className="space-y-2">
      <h3 id="things-title" className="text-sm font-semibold">
        Things to look at
      </h3>
      {issues.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing right now. Every organisation is running normally.</p>
      ) : (
        <ul className="divide-y divide-board-rule rounded-md border">
          {issues.map((issue) => (
            <li key={issue.key} className="flex gap-3 px-4 py-3">
              <span
                aria-hidden="true"
                className={cn(
                  "mt-1.5 size-2.5 shrink-0 rounded-full",
                  issue.severity === "danger" ? "bg-tone-danger-fg" : "bg-tone-warning-fg",
                )}
              />
              <div className="min-w-0 space-y-1">
                <p className="font-semibold">
                  <span className="sr-only">{issue.severity === "danger" ? "Failing: " : "Warning: "}</span>
                  {issue.title}
                </p>
                <p className="text-sm text-muted-foreground">{issue.detail}</p>
                <Link to={issue.to} className="inline-flex items-center gap-1 text-sm font-medium">
                  {issue.action}
                  <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
