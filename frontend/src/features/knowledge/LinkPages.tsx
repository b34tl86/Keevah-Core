import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ErrorState } from "@/components/common/states";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import type { KnowledgePage, KnowledgeSource } from "@/types/api";
import { pageTextQuery, sourcePagesQuery, type KnowledgeScope } from "./api";
import { bareUrl, plural } from "./format";

/**
 * "See the pages": every page a link read, by title and address, with the reason any page wasn't read, a warning on
 * a page that looks built by JavaScript, and View text: exactly what was read from the page, contact details
 * included, so an admin can check what Keevah answers from.
 */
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
            <>
              <ul className="divide-y divide-board-rule">
                {pages.data.map((page) => (
                  <PageRow key={page.locator} scope={scope} sourceId={link?.id ?? 0} page={page} />
                ))}
              </ul>
              <p className="border-t border-board-rule px-4 py-3 text-xs text-muted-foreground">
                Only pages beneath the link are read. If something is missing, such as a careers or contact page
                elsewhere on the site, add that page as a link of its own or as a note.
              </p>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/** A state as a dot and a word, with the reason beside it. */
function Flag({ word, reason }: { word: string; reason: string }) {
  return (
    <p className="flex flex-wrap items-center gap-x-1.5 text-xs">
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-tone-warning-fg" />
      <span className="font-semibold text-tone-warning-fg">{word}</span>
      <span aria-hidden="true" className="text-muted-foreground">
        ·
      </span>
      <span className="text-muted-foreground">{reason}</span>
    </p>
  );
}

function PageRow({ scope, sourceId, page }: { scope: KnowledgeScope; sourceId: number; page: KnowledgePage }) {
  const id = useId();
  const [showText, setShowText] = useState(false);
  const address = bareUrl(page.locator);
  const name = page.title || address;
  return (
    <li className="space-y-1 px-4 py-3 text-sm">
      <p className="font-medium [overflow-wrap:anywhere]">{name}</p>
      {page.title && <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{address}</p>}
      {page.status !== "read" && <Flag word="Not read" reason={page.reason || "no text on the page"} />}
      {page.warning && <Flag word="Little text" reason={page.warning} />}
      {page.status === "read" &&
        (page.has_text ? (
          <>
            <button
              type="button"
              className="text-xs font-medium text-foreground underline underline-offset-2 hover:no-underline"
              aria-expanded={showText}
              aria-controls={showText ? `${id}-text` : undefined}
              aria-label={`${showText ? "Hide" : "View"} the text read from ${name}`}
              onClick={() => setShowText((shown) => !shown)}
            >
              {showText ? "Hide text" : "View text"}
            </button>
            {showText && <PageText id={`${id}-text`} scope={scope} sourceId={sourceId} pageId={page.id} />}
          </>
        ) : (
          <p className="text-xs text-muted-foreground">Update the link to see the text read from this page.</p>
        ))}
    </li>
  );
}

function PageText({ id, scope, sourceId, pageId }: { id: string; scope: KnowledgeScope; sourceId: number; pageId: number }) {
  const text = useQuery(pageTextQuery(scope, sourceId, pageId));
  return (
    <div id={id} className="mt-1">
      {text.isPending ? (
        <div aria-busy="true">
          <span role="status" className="sr-only">
            Loading the text…
          </span>
          <Skeleton className="h-16 w-full" aria-hidden="true" />
        </div>
      ) : text.isError ? (
        <ErrorState error={text.error} title="Couldn't load the text" onRetry={() => void text.refetch()} />
      ) : text.data.text ? (
        // Scrolls when long, so it takes focus and is named for keyboard and screen reader users.
        <div
          role="region"
          tabIndex={0}
          aria-label={`Text read from ${text.data.title || bareUrl(text.data.locator)}`}
          className="max-h-80 overflow-y-auto rounded-md bg-muted px-3 py-2 text-xs whitespace-pre-line [overflow-wrap:anywhere]"
        >
          {text.data.text}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">Update the link to see the text read from this page.</p>
      )}
    </div>
  );
}
