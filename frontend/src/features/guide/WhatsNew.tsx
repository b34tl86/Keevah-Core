// What's new on About Keevah: the latest releases from CHANGELOG.md (whats-new.json, made at build time). The newest
// shows its changes (five, then Show all), the next two their one-line summary, and Older releases opens the rest,
// summaries only. A long change shows its first sentence until Show more.
import { ArrowRightIcon, ChevronDownIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import { ToneBadge } from "@/components/common/badges";
import { APP_NAME } from "@/lib/app";
import { formatCalendarDay } from "@/lib/format";
import { isLong, preview } from "./release-text";
import type { Release, WhatsNewItem } from "./whats-new";

/** Shown before Older releases: the newest with its changes and the next two as summaries. */
const SHOWN = 3;
/** The newest release's changes shown before Show all. */
const CHANGES_SHOWN = 5;

/** A text button in the link colour (the Brand's), 44 px tall on a phone. */
const textButton =
  "inline-flex min-h-11 items-center gap-1 rounded-sm text-sm font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-6";

/** Turns over when its button opens what it controls. */
function Chevron() {
  return <ChevronDownIcon aria-hidden="true" className="size-4 transition-transform group-aria-expanded:rotate-180 motion-reduce:transition-none" />;
}

export function WhatsNew({ releases, updatesLink = false }: { releases: readonly Release[]; updatesLink?: boolean }) {
  const [open, setOpen] = useState(false);
  const olderId = useId();
  if (!releases.length) return null;
  const older = releases.slice(SHOWN);
  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      <div className="divide-y divide-board-rule">
        {releases.slice(0, SHOWN).map((release, i) => (
          <ReleaseNote key={release.version} release={release} latest={i === 0} full={i === 0} />
        ))}
      </div>
      {(older.length > 0 || updatesLink) && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 border-t border-board-rule px-4 py-1 sm:px-5 sm:py-2">
          {older.length > 0 && (
            <button type="button" aria-expanded={open} aria-controls={olderId} onClick={() => setOpen((o) => !o)} className={`group ${textButton}`}>
              Older releases
              <Chevron />
            </button>
          )}
          {updatesLink && (
            <Link to="/system" className={`ms-auto ${textButton}`}>
              Updates on System health
              <ArrowRightIcon aria-hidden="true" className="size-3.5 rtl:rotate-180" />
            </Link>
          )}
        </div>
      )}
      {older.length > 0 && (
        <div id={olderId} hidden={!open} className="divide-y divide-board-rule border-t border-board-rule">
          {open && older.map((release) => <ReleaseNote key={release.version} release={release} />)}
        </div>
      )}
    </div>
  );
}

function ReleaseNote({ release, latest = false, full = false }: { release: Release; latest?: boolean; full?: boolean }) {
  return (
    <article aria-label={`${APP_NAME} ${release.version}`} className="px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <h3 className="text-base font-semibold tabular-nums">
          <span className="sr-only">{APP_NAME} </span>
          {release.version}
        </h3>
        <time dateTime={release.date} className="text-sm text-muted-foreground">
          {formatCalendarDay(release.date)}
        </time>
        {latest && <ToneBadge tone="info">Latest</ToneBadge>}
      </div>
      <p className="mt-1.5 text-sm">{release.summary}</p>
      {full && <Changes groups={release.groups} />}
    </article>
  );
}

/** The newest release's changes by group: the first five, and Show all for the rest. */
function Changes({ groups }: { groups: Release["groups"] }) {
  const [all, setAll] = useState(false);
  const id = useId();
  const total = groups.reduce((sum, g) => sum + g.items.length, 0);
  // How many changes come before each group, so the first five are counted across groups.
  const starts = groups.map((_, i) => groups.slice(0, i).reduce((sum, g) => sum + g.items.length, 0));
  const shown = groups
    .map((group, i) => ({ group, items: all ? group.items : group.items.slice(0, Math.max(0, CHANGES_SHOWN - starts[i]!)) }))
    .filter((g) => g.items.length > 0);
  return (
    <>
      <div id={id}>
        {shown.map(({ group, items }, i) => (
          // Keyed by place: a changelog can repeat a heading (two "Fixed" sections).
          <div key={i} className="mt-3">
            <h4 className="text-sm font-semibold">{group.label}</h4>
            <ul className="mt-1.5 list-disc space-y-1.5 ps-5 text-sm">
              {items.map((item, j) => (
                <Item key={j} item={item} />
              ))}
            </ul>
          </div>
        ))}
      </div>
      {total > CHANGES_SHOWN && (
        <button type="button" aria-expanded={all} aria-controls={id} onClick={() => setAll((a) => !a)} className={`group mt-2 ${textButton}`}>
          {all ? "Show fewer changes" : `Show all ${total} changes`}
          <Chevron />
        </button>
      )}
    </>
  );
}

function Item({ item }: { item: WhatsNewItem }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const long = isLong(item);
  const whole = !long || open;
  return (
    <li className="break-words">
      <div id={id}>
        {item.title && (
          <>
            <strong className="font-semibold">{/[.!?:]$/.test(item.title) ? item.title : `${item.title}.`}</strong>{" "}
          </>
        )}
        {whole ? item.text : preview(item.text)}
        {whole && item.details?.length ? (
          <ul className="mt-1 list-[circle] space-y-1 ps-5">
            {item.details.map((detail, i) => (
              <li key={i}>{detail}</li>
            ))}
          </ul>
        ) : null}
      </div>
      {long && (
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)} className={`group ${textButton}`}>
          {open ? "Show less" : "Show more"}{" "}
          <span className="sr-only">about {item.title ?? "this change"}</span>
          <Chevron />
        </button>
      )}
    </li>
  );
}
