// The manuals' index (#62): both manuals' sections, grouped by manual, with a find box.
import { useQuery } from "@tanstack/react-query";
import { SearchIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { EmptyState, ErrorState } from "@/components/common/states";
import { PageHeader } from "@/components/common/PageHeader";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { foldText } from "@/hooks/use-list-controls";
import { MANUALS, sectionPath, sectionsQuery } from "./guide-api";

const ROW =
  "flex min-h-11 flex-col justify-center rounded-md px-3 py-2 outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-0";

export function ManualIndexPage() {
  const sections = useQuery(sectionsQuery());
  const [query, setQuery] = useState("");
  const q = foldText(query.trim());
  const shown = (sections.data ?? []).filter((s) => !q || foldText(`${s.title} ${s.path.join(" ")}`).includes(q));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Manuals"
        description="Everything Keevah can do, section by section."
        back={{ to: "/about", label: "About Keevah" }}
      />
      <div className="relative max-w-md">
        <SearchIcon
          aria-hidden="true"
          className="pointer-events-none absolute inset-s-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
        />
        <Input
          type="search"
          aria-label="Find a section"
          placeholder="Find a section"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="h-11 ps-9 sm:h-9"
        />
      </div>
      {sections.data && sections.data.length > 0 && (
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {q ? `${shown.length} of ${sections.data.length} sections` : `${sections.data.length} sections`}
        </p>
      )}
      {sections.isPending ? (
        <div className="space-y-2" aria-busy="true">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-8 w-full max-w-xl" />
          <Skeleton className="h-8 w-full max-w-xl" />
        </div>
      ) : sections.isError ? (
        <ErrorState error={sections.error} title="Couldn't load the manuals" onRetry={() => void sections.refetch()} />
      ) : sections.data.length === 0 ? (
        <EmptyState title="No manuals yet" description="There are no sections to read." />
      ) : shown.length === 0 ? (
        <EmptyState
          title="No section matches"
          description={`No section matches "${query.trim()}". Try fewer or different words.`}
        />
      ) : (
        MANUALS.map((manual) => {
          const rows = shown.filter((s) => s.manual === manual.id);
          if (rows.length === 0) return null;
          return (
            <section key={manual.id} aria-labelledby={`manual-${manual.id}`} className="space-y-2">
              <h2 id={`manual-${manual.id}`} className="font-heading text-lg font-semibold">
                {manual.title}
              </h2>
              <ul className="max-w-3xl divide-y divide-border">
                {rows.map((s) => (
                  <li key={s.anchor}>
                    <Link to={sectionPath(s.anchor)} className={ROW}>
                      <span className="font-medium">{s.title}</span>
                      {s.path.length > 0 && <span className="text-sm text-muted-foreground">{s.path.join(" › ")}</span>}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          );
        })
      )}
    </div>
  );
}
