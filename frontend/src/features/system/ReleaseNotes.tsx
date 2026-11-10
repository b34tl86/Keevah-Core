// What's new: the changelog of every release between the installed one and the newest. On System health → Updates
// it's a preview of a fixed height, so long notes never stretch the page; the whole of it opens in a dialog, from
// there and from the dashboard's update notice.
import { CalendarClockIcon, DownloadIcon } from "lucide-react";
import { Fragment, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useReturnFocus } from "@/hooks/use-return-focus";
import type { ReleaseNote, UpdatesView } from "./api";

/** On the page: the newest release first, cut off at a fixed height and faded, with the rest a button away. */
export function WhatsNew({ notes, onOpen }: { notes: ReleaseNote[]; onOpen: () => void }) {
  if (!notes.length) return null;
  return <Preview notes={notes} onOpen={onOpen} />;
}

function Preview({ notes, onOpen }: { notes: ReleaseNote[]; onOpen: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const cut = useOverflows(box);
  return (
    <div className="space-y-3 border-t pt-4">
      <h3 className="text-sm font-semibold">What&apos;s new</h3>
      <div
        ref={box}
        data-testid="whats-new-preview"
        data-cut={cut || undefined}
        className="h-40 overflow-hidden data-cut:mask-b-from-60% data-cut:mask-b-to-100%"
      >
        <div className="space-y-4">
          {notes.map((note) => (
            <Release key={note.version} note={note} level="h4" />
          ))}
        </div>
      </div>
      {cut && (
        <Button variant="outline" size="sm" onClick={onOpen}>
          View release notes{notes.length > 1 && ` (${notes.length} releases)`}
        </Button>
      )}
    </div>
  );
}

/** Whether the element's content is taller than the element. Measured again whenever either changes size. */
function useOverflows(ref: RefObject<HTMLElement | null>) {
  const [overflows, setOverflows] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setOverflows(el.scrollHeight > el.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    return () => observer.disconnect();
  }, [ref]);
  return overflows;
}

/**
 * Every release waiting, newest first, in a dialog whose body scrolls. Update now and Schedule open the same dialogs
 * as the page's buttons, on top of this one, so cancelling them comes back here. Full screen on a phone.
 */
export function ReleaseNotesDialog({
  view,
  open,
  onOpenChange,
  onUpdateNow,
  onSchedule,
}: {
  view: UpdatesView;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onUpdateNow: () => void;
  onSchedule: () => void;
}) {
  const latest = view.latest ?? view.notes[0]?.version;
  const returnFocus = useReturnFocus();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        {...returnFocus}
        className={
          "flex max-h-[80dvh] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl " +
          "max-sm:top-0 max-sm:left-0 max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-none"
        }
      >
        <DialogHeader className="border-b p-4 pr-12">
          <DialogTitle>What&apos;s new in Keevah {latest}</DialogTitle>
          <DialogDescription>
            Keevah {view.installed} (installed) → Keevah {latest}
          </DialogDescription>
        </DialogHeader>
        <div
          role="region"
          aria-label="Release notes"
          tabIndex={0}
          className="min-h-0 flex-1 space-y-6 overflow-y-auto p-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:ring-inset"
        >
          {view.notes.map((note) => (
            <Release key={note.version} note={note} level="h3" />
          ))}
        </div>
        <DialogFooter className="m-0 rounded-b-xl max-sm:rounded-none max-sm:pb-[max(1rem,env(safe-area-inset-bottom))]">
          <DialogClose asChild>
            <Button variant="outline">Close</Button>
          </DialogClose>
          {view.latest && !view.scheduled && (
            <>
              <Button variant="outline" onClick={onSchedule}>
                <CalendarClockIcon data-icon="inline-start" aria-hidden="true" />
                Schedule
              </Button>
              <Button onClick={onUpdateNow}>
                <DownloadIcon data-icon="inline-start" aria-hidden="true" />
                Update now
              </Button>
            </>
          )}
          {view.latest && view.scheduled && (
            <Button variant="outline" onClick={onSchedule}>
              <CalendarClockIcon data-icon="inline-start" aria-hidden="true" />
              Change schedule
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Release({ note, level: Heading }: { note: ReleaseNote; level: "h3" | "h4" }) {
  return (
    <article aria-label={`Keevah ${note.version}`} className="space-y-2 text-sm">
      <Heading className="font-medium">
        Keevah {note.version}
        {note.date && <span className="font-normal text-muted-foreground"> · {note.date}</span>}
      </Heading>
      <Notes body={note.body} />
    </article>
  );
}

/** The changelog's Markdown, as much of it as the changelog uses: headings, bullets, bold and code. */
function Notes({ body }: { body: string }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];
  const flush = () => {
    if (items.length) {
      blocks.push(
        <ul key={blocks.length} className="list-disc space-y-1 pl-5">
          {items.map((item, i) => (
            <li key={i}>{inline(item)}</li>
          ))}
        </ul>,
      );
    }
    items = [];
  };
  for (const raw of body.split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*- (.*)$/.exec(line);
    if (bullet) {
      items.push(bullet[1]!);
    } else if (/^\s{2,}\S/.test(line) && items.length) {
      items[items.length - 1] += ` ${line.trim()}`; // a bullet's continuation line
    } else {
      flush();
      const heading = /^#{3,4} (.*)$/.exec(line);
      if (heading) blocks.push(<h5 key={blocks.length} className="pt-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">{heading[1]}</h5>);
      else if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line)}</p>);
    }
  }
  flush();
  return <div className="space-y-2">{blocks}</div>;
}

function inline(text: string): ReactNode {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-medium">{part.slice(2, -2)}</strong>
    ) : part.startsWith("`") && part.endsWith("`") ? (
      <code key={i} className="rounded bg-muted px-1 font-mono text-xs">{part.slice(1, -1)}</code>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}
