// What's new on About Keevah: the latest releases from CHANGELOG.md (whats-new.json, made at build time). The newest
// shows everything in it, the next two their one-line summary, and Older releases opens the rest, summaries only.
import { ArrowRightIcon, ChevronDownIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import { APP_NAME } from "@/lib/app";
import { formatCalendarDay } from "@/lib/format";
import type { Release, WhatsNewItem } from "./whats-new";

/** Shown before Older releases: the newest in full and the next two as summaries. */
const SHOWN = 3;

const tapTarget =
  "inline-flex min-h-11 items-center gap-1 rounded-sm text-sm font-medium text-tone-info-fg underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-9";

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
        <div className="flex flex-wrap items-center justify-between gap-x-4 border-t border-board-rule px-4 py-1 sm:px-5">
          {older.length > 0 && (
            <button type="button" aria-expanded={open} aria-controls={olderId} onClick={() => setOpen((o) => !o)} className={`group ${tapTarget}`}>
              Older releases
              <ChevronDownIcon aria-hidden="true" className="size-4 transition-transform group-aria-expanded:rotate-180 motion-reduce:transition-none" />
            </button>
          )}
          {updatesLink && (
            <Link to="/system" className={`ms-auto ${tapTarget}`}>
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
      <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <h3 className="text-base font-semibold tabular-nums">
          <span className="sr-only">{APP_NAME} </span>
          {release.version}
        </h3>
        <time dateTime={release.date} className="text-sm text-muted-foreground">
          {formatCalendarDay(release.date)}
        </time>
        {latest && (
          <span className="self-center rounded-sm bg-wayfinding px-1.5 py-1 text-[11px] leading-none font-semibold tracking-[0.06em] text-board-head uppercase">
            Latest
          </span>
        )}
      </div>
      <p className="mt-1.5 text-sm">{release.summary}</p>
      {full &&
        release.groups.map((group) => (
          <div key={group.label} className="mt-3">
            <h4 className="text-xs font-semibold tracking-[0.06em] text-muted-foreground uppercase">{group.label}</h4>
            <ul className="mt-1.5 list-disc space-y-1.5 ps-5 text-sm">
              {group.items.map((item, i) => (
                <Item key={i} item={item} />
              ))}
            </ul>
          </div>
        ))}
    </article>
  );
}

function Item({ item }: { item: WhatsNewItem }) {
  return (
    <li className="break-words">
      {item.title && (
        <>
          <strong className="font-semibold">{/[.!?:]$/.test(item.title) ? item.title : `${item.title}.`}</strong>{" "}
        </>
      )}
      {item.text}
      {item.details?.length ? (
        <ul className="mt-1 list-[circle] space-y-1 ps-5">
          {item.details.map((detail, i) => (
            <li key={i}>{detail}</li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}
