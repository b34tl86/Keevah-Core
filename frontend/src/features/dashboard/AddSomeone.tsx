// "Add someone" on a live call (#57): bring a colleague, a department or an outside number into the call. The
// button is small; the dialog, with its choices, is downloaded the first time it's opened.
import { useIsMutating, useMutation, useQuery } from "@tanstack/react-query";
import { UserPlusIcon } from "lucide-react";
import { lazy, Suspense, useId, useState } from "react";
import { toast } from "sonner";
import { useAuth } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { can } from "@/lib/capabilities";
import { errorMessage } from "@/lib/errors";
import type { LiveCall } from "@/types/api";
import { addToMeeting, liveCallOptionsQuery, type AddResult, type MeetingAdd } from "./api";

const AddSomeoneDialog = lazy(() => import("./AddSomeoneDialog"));

const NOTES_FAILED = "Keeva couldn't join. The meeting carries on.";

function announce({ result, label, notes }: AddResult) {
  if (result === "added") toast.success(`${label} joined.`);
  else if (result === "no_answer") toast.info(`${label} didn't answer.`);
  else if (result === "declined") toast.info(`${label} said no.`);
  else toast.info("Your phone didn't answer, so nobody was added. Keeva is still with the caller.");
  if (notes === "failed") toast.error(NOTES_FAILED);
}

/** Shown when the organisation has meetings on and allows live transfers, and this person may start meetings.
 * `full` disables it with a hint (a meeting at its most). */
export function AddSomeone({ call, full = false }: { call: LiveCall; full?: boolean }) {
  const { user } = useAuth();
  const options = useQuery(liveCallOptionsQuery(call.tenant_id)).data;
  const [open, setOpen] = useState(false);
  const hintId = useId();
  // The add can take minutes. It belongs to the call, not the dialog: the dialog may be closed meanwhile, and a second
  // add for this call waits for it.
  const adding = useIsMutating({ mutationKey: ["meeting-add", call.call_uuid] }) > 0;
  const add = useMutation({
    mutationKey: ["meeting-add", call.call_uuid],
    mutationFn: (who: MeetingAdd) => addToMeeting(call, who),
    meta: { handlesErrors: true },
    onSuccess: (result) => {
      announce(result);
      setOpen(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (!options?.can_meet || !options.meetings_enabled || !options.allow_live_transfer) return null;
  if (!can(user, "calls.meetings") || call.status === "ended" || call.status === "ending") return null;
  // Like Take call: not while the call is being put through, or someone else is putting it through.
  const busy = !adding && (call.status === "transferring" || Boolean(call.taken_by));
  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        className="min-h-11 w-full sm:w-auto"
        disabled={full || adding || busy}
        aria-describedby={full ? hintId : undefined}
        onClick={() => setOpen(true)}
      >
        <UserPlusIcon data-icon="inline-start" aria-hidden="true" />
        Add someone
      </Button>
      {adding && !open && (
        <p role="status" className="text-xs text-muted-foreground">
          Adding someone. Keeva will tell you how it went.
        </p>
      )}
      {full && (
        <p id={hintId} className="text-xs text-muted-foreground">
          This meeting is full.
        </p>
      )}
      {open && (
        <Suspense fallback={null}>
          <AddSomeoneDialog call={call} meeting={call.status === "meeting"} pending={adding} onAdd={(who) => add.mutate(who)} onClose={() => setOpen(false)} />
        </Suspense>
      )}
    </div>
  );
}
