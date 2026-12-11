// "Add someone" on a live call (#57): bring a colleague, a department or an outside number into the call. The
// button is small; the dialog, with its choices, is downloaded the first time it's opened.
import { useQuery } from "@tanstack/react-query";
import { UserPlusIcon } from "lucide-react";
import { lazy, Suspense, useId, useState } from "react";
import { useAuth } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { can } from "@/lib/capabilities";
import type { LiveCall } from "@/types/api";
import { liveCallOptionsQuery } from "./api";

const AddSomeoneDialog = lazy(() => import("./AddSomeoneDialog"));

/** Shown when the organisation has meetings on and allows live transfers, and this person may start meetings.
 * `full` disables it with a hint (a meeting at its most). */
export function AddSomeone({ call, full = false }: { call: LiveCall; full?: boolean }) {
  const { user } = useAuth();
  const options = useQuery(liveCallOptionsQuery(call.tenant_id)).data;
  const [open, setOpen] = useState(false);
  const hintId = useId();
  if (!options?.can_meet || !options.meetings_enabled || !options.allow_live_transfer) return null;
  if (!can(user, "calls.meetings") || call.status === "ended" || call.status === "ending") return null;
  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        className="min-h-11 w-full sm:w-auto"
        disabled={full}
        aria-describedby={full ? hintId : undefined}
        onClick={() => setOpen(true)}
      >
        <UserPlusIcon data-icon="inline-start" aria-hidden="true" />
        Add someone
      </Button>
      {full && (
        <p id={hintId} className="text-xs text-muted-foreground">
          This meeting is full.
        </p>
      )}
      {open && (
        <Suspense fallback={null}>
          <AddSomeoneDialog call={call} onClose={() => setOpen(false)} />
        </Suspense>
      )}
    </div>
  );
}
