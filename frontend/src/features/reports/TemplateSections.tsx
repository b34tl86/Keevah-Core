// The Reports page's "My templates" and "Shared with me" lists, under the ready-made reports.
import { useQuery } from "@tanstack/react-query";
import { ChevronRightIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { templateHref, templatesQuery, type TemplateSummary } from "./templates";

function Row({ t, operator, line }: { t: TemplateSummary; operator: boolean; line: string }) {
  return (
    <li>
      <Link
        to={templateHref(t, operator)}
        className="flex items-center gap-4 px-4 py-3 transition-colors outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className="block font-medium wrap-anywhere">{t.name}</span>
          <span className="block text-sm text-muted-foreground wrap-anywhere">{line}</span>
        </span>
        <ChevronRightIcon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground" />
      </Link>
    </li>
  );
}

function Section({ id, heading, empty, children }: { id: string; heading: string; empty: string | null; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h2 id={id} className="text-base font-semibold">
        {heading}
      </h2>
      {empty !== null ? (
        <p className="rounded-md border bg-card px-4 py-3 text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul aria-label={heading} className="divide-y divide-board-rule overflow-hidden rounded-md border bg-card">
          {children}
        </ul>
      )}
    </section>
  );
}

export function TemplateSections() {
  const user = useUser();
  const templates = useQuery(templatesQuery(null));

  if (templates.isPending) {
    return (
      <div aria-hidden="true" className="space-y-2">
        <Skeleton className="h-5 w-32" />
        <Skeleton className="h-14 w-full" />
      </div>
    );
  }
  if (templates.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border bg-card px-4 py-3">
        <p className="text-sm font-medium">Couldn't load your templates</p>
        <Button variant="outline" size="sm" onClick={() => void templates.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  const { mine, shared, can_build } = templates.data;
  const operator = user.is_super_admin;
  return (
    <>
      {(can_build || mine.length > 0) && (
        <Section
          id="my-templates"
          heading="My templates"
          empty={mine.length ? null : "No templates yet. Open a report, set its filters and choose Save as template."}
        >
          {mine.map((t) => (
            <Row
              key={t.id}
              t={t}
              operator={operator}
              line={`${t.report_title} · ${t.shared_with.length ? `Shared with ${t.shared_with.join(", ")}` : "Private"}`}
            />
          ))}
        </Section>
      )}
      <Section id="shared-with-me" heading="Shared with me" empty={shared.length ? null : "Nothing is shared with you yet."}>
        {shared.map((t) => (
          <Row key={t.id} t={t} operator={operator} line={`${t.report_title} · From ${t.owner_name}`} />
        ))}
      </Section>
    </>
  );
}
