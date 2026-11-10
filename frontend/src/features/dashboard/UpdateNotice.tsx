import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { updatesKey, updatesQuery } from "@/features/system/api";
import { ReleaseNotesDialog } from "@/features/system/ReleaseNotes";
import { UpdateDialog, type UpdateMode } from "@/features/system/UpdateDialog";
import { formatLocal, underWay } from "@/features/system/updates";

/**
 * One quiet line for super admins when a newer release is out (Keevah checks daily), or one is scheduled or under
 * way. Nothing at all otherwise, or where this installation is updated by hand. See what's new opens the release
 * notes right here, with Update now and Schedule, as on System health → Updates.
 */
export function UpdateNotice() {
  const queryClient = useQueryClient();
  const updates = useQuery({ ...updatesQuery(), staleTime: 5 * 60_000 });
  const [notesOpen, setNotesOpen] = useState(false);
  const [dialog, setDialog] = useState<UpdateMode | null>(null);
  const view = updates.data;
  if (!view?.available) return null;
  const busy = underWay(view);
  const text = busy
    ? "Keevah is updating. The dashboard may be unavailable for a minute or two."
    : view.scheduled
      ? `Keevah ${view.scheduled.version} will be installed on ${formatLocal(view.scheduled.at)}.`
      : view.latest
        ? `Keevah ${view.latest} is available.`
        : null;
  if (!text) return null;
  const offer = view.latest && !view.scheduled && !busy;
  const notes = offer && view.notes?.length > 0;
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-md border bg-card px-4 py-2.5 text-sm">
      <p className="min-w-0 grow">{text}</p>
      {notes ? (
        <Button variant="link" className="h-auto p-0 font-medium underline" onClick={() => setNotesOpen(true)}>
          See what&apos;s new
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Button>
      ) : (
        <Link to="/system#updates" className="inline-flex items-center gap-1 font-medium underline">
          {offer ? "See what's new" : "Open Updates"}
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Link>
      )}
      {view.latest && (
        <>
          {notes && (
            <ReleaseNotesDialog
              view={view}
              open={notesOpen}
              onOpenChange={setNotesOpen}
              onUpdateNow={() => setDialog("now")}
              onSchedule={() => setDialog("schedule")}
            />
          )}
          <UpdateDialog
            view={view}
            mode={dialog}
            onOpenChange={(open) => !open && setDialog(null)}
            onDone={(next) => {
              queryClient.setQueryData(updatesKey, next);
              setDialog(null);
              setNotesOpen(false);
            }}
          />
        </>
      )}
    </div>
  );
}
