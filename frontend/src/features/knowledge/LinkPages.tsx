import { useQuery } from "@tanstack/react-query";
import { ErrorState } from "@/components/common/states";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import type { KnowledgeSource } from "@/types/api";
import { sourcePagesQuery, type KnowledgeScope } from "./api";
import { bareUrl, plural } from "./format";

/** "See the pages": every page a link read, by title and address, with the reason any page wasn't read. */
export function LinkPages({
  scope,
  link,
  open,
  onOpenChange,
  returnFocusTo,
}: {
  scope: KnowledgeScope;
  link: KnowledgeSource | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The "See the pages" button that opened it: the sheet has no trigger of its own to return focus to. */
  returnFocusTo: () => HTMLElement | null;
}) {
  const pages = useQuery({ ...sourcePagesQuery(scope, link?.id ?? 0), enabled: open && link !== null });
  const summary = link
    ? [plural(link.pages_read, "page") + " read", link.pages_skipped ? `${link.pages_skipped} not read` : null]
        .filter(Boolean)
        .join(" · ")
    : "";

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full gap-0 data-[side=right]:sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          const target = returnFocusTo();
          if (!target?.isConnected) return; // the link was removed meanwhile: let Radix decide
          event.preventDefault();
          target.focus();
        }}
      >
        <SheetHeader className="border-b pr-12">
          <SheetTitle className="text-lg font-semibold [overflow-wrap:anywhere]">Pages from {link?.title}</SheetTitle>
          <SheetDescription className="tabular-nums">{summary}</SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {pages.isPending ? (
            <div className="space-y-3 p-4" aria-busy="true">
              <span role="status" className="sr-only">
                Loading the pages…
              </span>
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-10 w-full" aria-hidden="true" />
              ))}
            </div>
          ) : pages.isError ? (
            <ErrorState error={pages.error} title="Couldn't load the pages" onRetry={() => void pages.refetch()} />
          ) : pages.data.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">No pages yet.</p>
          ) : (
            <ul className="divide-y divide-board-rule">
              {pages.data.map((page) => {
                const address = bareUrl(page.locator);
                return (
                  <li key={page.locator} className="space-y-0.5 px-4 py-3 text-sm">
                    <p className="font-medium [overflow-wrap:anywhere]">{page.title || address}</p>
                    {page.title && <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{address}</p>}
                    {page.status !== "read" && (
                      // A state is a dot and a word, with the reason beside it.
                      <p className="flex flex-wrap items-center gap-x-1.5 text-xs">
                        <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-tone-warning-fg" />
                        <span className="font-semibold text-tone-warning-fg">Not read</span>
                        <span aria-hidden="true" className="text-muted-foreground">
                          ·
                        </span>
                        <span className="text-muted-foreground">{page.reason || "no text on the page"}</span>
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
