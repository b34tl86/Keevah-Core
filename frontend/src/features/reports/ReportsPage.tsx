// The report catalogue: one row per report, each a link to the report itself.
import { useQuery } from "@tanstack/react-query";
import { ChevronRightIcon, PlusIcon } from "lucide-react";
import { Link } from "react-router";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { PageHeader } from "@/components/common/PageHeader";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/lib/capabilities";
import { catalogQuery } from "./api";
import { DownloadsList } from "./DownloadsList";
import { TemplateSections } from "./TemplateSections";

export function ReportsPage() {
  // The "Open Downloads" toast links here (/reports#downloads).
  useScrollToHash();
  const catalog = useQuery(catalogQuery(null));
  const can = useCan();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        description="Ready-made reports of your calls. Open one to change its filters, print it or download it."
        actions={
          can("reports.build") && (
            <Button asChild variant="outline">
              <Link to="/reports/new">
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                New report
              </Link>
            </Button>
          )
        }
      />
      <section aria-labelledby="ready-made" className="space-y-2">
        <h2 id="ready-made" className="text-base font-semibold">
          Ready-made
        </h2>
        {catalog.isPending ? (
          <div
            aria-hidden="true"
            className="divide-y divide-board-rule rounded-md border bg-card"
          >
            {Array.from({ length: 4 }, (_, i) => (
              <div key={i} className="space-y-2 px-4 py-3">
                <Skeleton className="h-4 w-40 max-w-full" />
                <Skeleton className="h-3 w-72 max-w-full" />
              </div>
            ))}
          </div>
        ) : catalog.isError ? (
          <ErrorState
            error={catalog.error}
            title="Couldn't load the reports"
            onRetry={() => void catalog.refetch()}
          />
        ) : (
          <ul
            aria-label="Ready-made"
            className="divide-y divide-board-rule overflow-hidden rounded-md border bg-card"
          >
            {catalog.data.reports.map((report) => (
              <li key={report.key}>
                <Link
                  to={`/reports/${report.key}`}
                  className="flex items-center gap-4 px-4 py-3 transition-colors outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset"
                >
                  <span className="min-w-0 flex-1 space-y-0.5">
                    <span className="block font-medium">{report.title}</span>
                    <span className="block text-sm text-muted-foreground">
                      {report.description}
                    </span>
                  </span>
                  <ChevronRightIcon
                    aria-hidden="true"
                    className="size-4 shrink-0 text-muted-foreground"
                  />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
      <TemplateSections />
      <DownloadsList />
    </div>
  );
}
