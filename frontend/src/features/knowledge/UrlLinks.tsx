import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatDateTime } from "@/lib/format";
import type { KnowledgeSource } from "@/types/api";
import { knowledgeApi, knowledgeKeys, type KnowledgeScope } from "./api";
import { refocusSoon } from "@/lib/focus";
import { failureText, isWebAddress, sentence, withScheme } from "./format";
import { KnowledgeSection } from "./KnowledgeSection";
import { LinkPages } from "./LinkPages";
import { StateLine } from "./StateLine";

/**
 * Web addresses read with the pages beneath them. Each has its own Update (read it again now) and Remove, and
 * "See the pages and text" lists what was read, the text read from each page, and why anything wasn't. Several per
 * organisation, up to 10.
 */
export function UrlLinks({
  scope,
  links,
  name,
  canEdit = true,
}: {
  scope: KnowledgeScope;
  links: KnowledgeSource[];
  name: string;
  /** knowledge.edit: add, update and remove. Without it the list is read only. */
  canEdit?: boolean;
}) {
  const id = useId();
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const field = useRef<HTMLInputElement>(null);
  const [address, setAddress] = useState("");
  const [addError, setAddError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [rowError, setRowError] = useState<{ id: number; text: string } | null>(null);
  // Kept while the sheet closes so its content doesn't blank out.
  const [pages, setPages] = useState<{ open: boolean; link: KnowledgeSource | null }>({ open: false, link: null });
  const pagesTrigger = useRef<HTMLElement | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: knowledgeKeys.all });

  const add = useMutation({
    mutationFn: (url: string) => knowledgeApi.addLink(scope, url),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setAddError(null),
    onSuccess: async (link) => {
      setAddress("");
      setAnnouncement(`${link.title} added. Reading it now.`);
      await refresh();
    },
    onError: (error) => setAddError(failureText(error, "url")),
  });

  const update = useMutation({
    mutationFn: (link: KnowledgeSource) => knowledgeApi.updateLink(scope, link.id),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setRowError(null),
    onSuccess: async (_data, link) => {
      setAnnouncement(`Reading ${link.title} again.`);
      await refresh();
    },
    onError: (error, link) => setRowError({ id: link.id, text: failureText(error) }),
  });

  const remove = useMutation({
    mutationFn: (link: KnowledgeSource) => knowledgeApi.removeSource(scope, link.id),
    // Errors are shown where the action happened; no toast as well.
    meta: { handlesErrors: true },
    onMutate: () => setRowError(null),
    onSuccess: async (_data, link) => {
      setAnnouncement(`${link.title} removed.`);
      await refresh();
      field.current?.focus();
    },
    onError: (error, link) => setRowError({ id: link.id, text: failureText(error) }),
  });

  const onAdd = (event: FormEvent) => {
    event.preventDefault();
    const url = withScheme(address);
    if (!url) {
      setAddError("Enter a web address, such as https://www.example.com/products.");
      field.current?.focus();
      return;
    }
    add.mutate(url);
  };

  const onRemove = async (link: KnowledgeSource, trigger: HTMLElement) => {
    const ok = await confirm({
      title: `Remove ${link.title}?`,
      description: `${sentence(name)} stops answering from it.`,
      confirmLabel: "Remove",
      destructive: true,
    });
    if (ok) remove.mutate(link);
    else refocusSoon(trigger);
  };

  return (
    <KnowledgeSection
      id="links"
      title="URL links"
      flush
      tabbed
      description="Up to 10 links and 200 pages each."
      info="A web page and the pages beneath it, read now and whenever you press Update."
    >
      {canEdit && (
      <form onSubmit={onAdd} noValidate className="grid gap-x-2 gap-y-1.5 border-b border-board-rule px-(--card-spacing) py-3 sm:grid-cols-[minmax(0,1fr)_auto]">
        <Label htmlFor={`${id}-url`} className="sm:col-span-2">
          Web address
        </Label>
        <Input
          ref={field}
          id={`${id}-url`}
          type="url"
          inputMode="url"
          autoComplete="url"
          spellCheck={false}
          placeholder="https://www.example.com/products"
          value={address}
          onChange={(e) => setAddress(e.target.value)}
          aria-invalid={addError ? true : undefined}
          aria-describedby={addError ? `${id}-url-error` : undefined}
        />
        <Button type="submit" variant="outline" disabled={add.isPending}>
          Add a URL link
        </Button>
        {addError && (
          <p id={`${id}-url-error`} role="alert" className="text-sm text-destructive sm:col-span-2">
            {addError}
          </p>
        )}
      </form>
      )}
      <p role="status" className="sr-only">
        {announcement}
      </p>

      {links.length === 0 ? (
        <p className="px-(--card-spacing) py-3 text-sm text-muted-foreground">No URL links yet.</p>
      ) : (
        <ul className="divide-y divide-board-rule">
          {links.map((link) => {
            const error = rowError?.id === link.id ? rowError.text : null;
            const meta = [
              link.read_at ? `Last read ${formatDateTime(link.read_at)}` : null,
              link.added_by_name ? `added by ${link.added_by_name}` : null,
            ].filter(Boolean);
            const hasPages = link.pages_read + link.pages_skipped > 0;
            return (
              <li key={link.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-(--card-spacing) py-3">
                <div className="min-w-0 flex-[1_1_18rem] space-y-1">
                  <p className="font-medium [overflow-wrap:anywhere]">
                    {isWebAddress(link.url) ? (
                      <a href={link.url} target="_blank" rel="noopener noreferrer" aria-label={`${link.title} (opens in a new tab)`}>
                        {link.title}
                      </a>
                    ) : (
                      link.title
                    )}
                  </p>
                  <StateLine item={link} />
                  {(meta.length > 0 || hasPages) && (
                    <p className="text-xs text-muted-foreground tabular-nums">
                      {sentence(meta.join(" · "))}
                      {hasPages && (
                        <>
                          {meta.length > 0 && <span aria-hidden="true"> · </span>}
                          <button
                            type="button"
                            className="font-medium text-foreground underline underline-offset-2 hover:no-underline"
                            aria-label={`See the pages and text from ${link.title}`}
                            onClick={(e) => {
                              pagesTrigger.current = e.currentTarget;
                              setPages({ open: true, link });
                            }}
                          >
                            See the pages and text
                          </button>
                        </>
                      )}
                    </p>
                  )}
                </div>
                {canEdit && (
                <div className="flex shrink-0 gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={update.isPending && update.variables?.id === link.id}
                    aria-label={`Update ${link.title}`}
                    onClick={() => update.mutate(link)}
                  >
                    Update
                  </Button>
                  <Button
                    variant="destructive"
                    size="sm"
                    disabled={remove.isPending && remove.variables?.id === link.id}
                    aria-label={`Remove ${link.title}`}
                    onClick={(e) => void onRemove(link, e.currentTarget)}
                  >
                    Remove
                  </Button>
                </div>
                )}
                {error && (
                  <p role="alert" className="basis-full text-sm text-destructive">
                    {error}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <LinkPages
        scope={scope}
        link={pages.link}
        open={pages.open}
        onOpenChange={(open) => setPages((p) => ({ ...p, open }))}
        returnFocusTo={() => pagesTrigger.current}
      />
    </KnowledgeSection>
  );
}
