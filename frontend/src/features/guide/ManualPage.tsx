// One manual section (#62): its blocks, a breadcrumb, and the sections either side of it in manual order.
import { useQuery } from "@tanstack/react-query";
import { ArrowLeftIcon, ArrowRightIcon, ChevronRightIcon } from "lucide-react";
import { Link, useParams } from "react-router";
import { ErrorState } from "@/components/common/states";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/errors";
import { ManualBlocks } from "./ManualBlocks";
import { MANUALS_PATH, sectionPath, sectionQuery, sectionsQuery } from "./guide-api";

const LINK =
  "inline-flex min-h-11 items-center gap-1 rounded-sm text-sm font-medium text-tone-info-fg underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8";
const NOT_FOUND = "That section isn't in the manuals";
const CRUMB =
  "inline-flex min-h-11 items-center rounded-sm underline-offset-4 sm:min-h-0 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50";

const BackLink = () => (
  <Link to={MANUALS_PATH} className={LINK}>
    <ArrowLeftIcon className="size-4 rtl:rotate-180" aria-hidden="true" />
    Back to the manuals
  </Link>
);

const Chevron = () => (
  <li aria-hidden="true">
    <ChevronRightIcon className="size-3.5 rtl:rotate-180" />
  </li>
);

export function ManualPage() {
  const { anchor = "" } = useParams();
  const section = useQuery(sectionQuery(anchor));
  const sections = useQuery(sectionsQuery());
  const missing = section.error instanceof ApiError && section.error.status === 404;
  useDocumentTitle(missing ? NOT_FOUND : (section.data?.title ?? "Manuals"));

  if (section.isPending) {
    return (
      <div className="space-y-4" aria-busy="true">
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-24 w-full max-w-[70ch]" />
      </div>
    );
  }
  if (section.isError) {
    if (missing) {
      return (
        <div className="space-y-4">
          <PageHeader title={NOT_FOUND} description="It may have been renamed. Pick it from the list." />
          <BackLink />
        </div>
      );
    }
    return <ErrorState error={section.error} title="Couldn't load this section" onRetry={() => void section.refetch()} />;
  }

  const list = sections.data ?? [];
  const at = list.findIndex((s) => s.anchor === section.data.anchor);
  const prev = at > 0 ? list[at - 1] : null;
  const next = at >= 0 && at < list.length - 1 ? list[at + 1] : null;

  return (
    <article className="space-y-6">
      <div className="space-y-2">
        <nav aria-label="Breadcrumb">
          <ol className="flex flex-wrap items-center gap-x-1 text-sm text-muted-foreground">
            <li>
              <Link to="/about" className={CRUMB}>
                About Keevah
              </Link>
            </li>
            <Chevron />
            <li>
              <Link to={MANUALS_PATH} className={CRUMB}>
                Manuals
              </Link>
            </li>
            <Chevron />
            <li aria-current="page" className="text-foreground">
              {section.data.title}
            </li>
          </ol>
        </nav>
        <h1 className="font-heading text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance">
          {section.data.title}
        </h1>
        {section.data.path.length > 0 && <p className="text-sm text-muted-foreground">{section.data.path.join(" › ")}</p>}
      </div>
      <ManualBlocks blocks={section.data.blocks} />
      <nav
        aria-label="Other sections"
        className="flex flex-col gap-2 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between"
      >
        {sections.isError && (
          <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            Couldn't load the other sections.
            <button type="button" onClick={() => void sections.refetch()} className={LINK}>
              Try again
            </button>
          </p>
        )}
        {prev ? (
          <Link to={sectionPath(prev.anchor)} className={LINK}>
            <ArrowLeftIcon className="size-4 shrink-0 rtl:rotate-180" aria-hidden="true" />
            <span>Previous: {prev.title}</span>
          </Link>
        ) : (
          <span />
        )}
        {next && (
          <Link to={sectionPath(next.anchor)} className={LINK}>
            <span>Next: {next.title}</span>
            <ArrowRightIcon className="size-4 shrink-0 rtl:rotate-180" aria-hidden="true" />
          </Link>
        )}
      </nav>
      <BackLink />
    </article>
  );
}
