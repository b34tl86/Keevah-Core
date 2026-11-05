import { useQuery } from "@tanstack/react-query";
import { ArrowRightIcon } from "lucide-react";
import { Link } from "react-router";
import { updatesQuery } from "@/features/system/api";
import { formatLocal, underWay } from "@/features/system/updates";

/**
 * One quiet line for super admins when a newer release is out (Keevah checks daily), or one is scheduled or under
 * way. Nothing at all otherwise, or where this installation is updated by hand.
 */
export function UpdateNotice() {
  const updates = useQuery({ ...updatesQuery(), staleTime: 5 * 60_000 });
  const view = updates.data;
  if (!view?.available) return null;
  const text = underWay(view)
    ? "Keevah is updating. The dashboard may be unavailable for a minute or two."
    : view.scheduled
      ? `Keevah ${view.scheduled.version} will be installed on ${formatLocal(view.scheduled.at)}.`
      : view.latest
        ? `Keevah ${view.latest} is available.`
        : null;
  if (!text) return null;
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-md border bg-card px-4 py-2.5 text-sm">
      <p className="min-w-0 grow">{text}</p>
      <Link to="/system#updates" className="inline-flex items-center gap-1 font-medium underline">
        {view.latest && !view.scheduled && !underWay(view) ? "See what's new" : "Open Updates"}
        <ArrowRightIcon className="size-3.5" aria-hidden="true" />
      </Link>
    </div>
  );
}
