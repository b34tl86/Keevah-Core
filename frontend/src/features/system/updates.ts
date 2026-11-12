// Helpers for System health → Updates, shared by its section and the dashboard's notice.
import { parseUtc, pluralize } from "@/lib/format";
import type { UpdatesView } from "./api";


/** Backing up, waiting for the updater, or the updater running. */
export function underWay(view: UpdatesView | undefined): boolean {
  if (!view) return false;
  if (view.preparing && !view.preparing.error) return true;
  return !!view.run && !view.run.outcome;
}

/** A rollback under way: asked for (waiting for the updater) or running. */
export function isRollback(view: UpdatesView): boolean {
  return (view.run && !view.run.outcome ? view.run.action : view.preparing?.action) === "rollback";
}

// Scheduled times are picked and shown in this browser's time zone (super admins otherwise see UTC).
const localFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZoneName: "short",
});
export const formatLocal = (utc: string | null | undefined) => {
  const date = parseUtc(utc);
  return date ? localFormat.format(date) : "—";
};

/** A `datetime-local` value ("2026-11-06T02:00", this browser's time) as UTC ISO; null when it isn't a time. */
export function localInputToUtc(value: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/** "just now", "5 minutes ago", "3 hours ago", "3 days ago": how long since the last backup. */
export function agoText(utc: string | null | undefined, now = Date.now()): string | null {
  const at = parseUtc(utc);
  if (!at) return null;
  const minutes = Math.max(0, Math.floor((now - at.getTime()) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${pluralize(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${pluralize(hours, "hour")} ago`;
  return `${pluralize(Math.floor(hours / 24), "day")} ago`;
}

/** Tomorrow at 02:00 in this browser's time, as a `datetime-local` value: a quiet hour to start from. */
export function tomorrowAtTwo(now = new Date()): string {
  const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 2, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T02:00`;
}
