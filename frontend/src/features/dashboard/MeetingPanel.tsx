// The meeting on a live call (#57): who is in it and in what state, with Drop, Leave and End meeting.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { toast } from "sonner";
import { useAuth } from "@/auth/auth";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { formatTime } from "@/lib/format";
import { errorMessage } from "@/lib/errors";
import type { LiveCall, LivePerson } from "@/types/api";
import { AddSomeone } from "./AddSomeone";
import { dropFromMeeting, endMeeting, leaveMeeting, liveCallOptionsQuery, setMeetingNotes } from "./api";

function stateText(person: LivePerson) {
  switch (person.state) {
    case "ringing":
      return "Ringing";
    case "in":
      return person.joined_at ? `Joined ${formatTime(person.joined_at)}` : "In the meeting";
    case "left":
      return "Left";
    case "no_answer":
      return "Didn't answer";
    case "declined":
      return "Said no";
    default:
      return "Couldn't connect";
  }
}

/** Keeva taking notes in the room (#57): a switch named by its visible "Take notes", and a line saying so. */
function NotesSwitch({ call, on, canAct }: { call: LiveCall; on: boolean; canAct: boolean }) {
  const labelId = useId();
  const toggle = useMutation({
    mutationFn: (next: boolean) => setMeetingNotes(call, next),
    meta: { handlesErrors: true },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const joining = toggle.isPending && !on;
  const text = on ? "Keeva is taking notes" : joining ? "Keeva is joining…" : "Keeva isn't taking notes";
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2">
      <p role="status" className="text-sm">
        {text}
      </p>
      {canAct && (
        <span className="flex shrink-0 items-center gap-2">
          <span id={labelId} className="text-sm">
            Take notes
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={on}
            aria-labelledby={labelId}
            disabled={toggle.isPending}
            onClick={() => toggle.mutate(!on)}
            className="relative inline-flex min-h-11 w-12 shrink-0 items-center justify-center rounded-full outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
          >
            <span aria-hidden="true" className={`flex h-6 w-11 items-center rounded-full border p-0.5 transition-colors ${on ? "border-primary bg-primary" : "bg-input/50"}`}>
              <span className={`size-4 rounded-full bg-background shadow transition-transform motion-reduce:transition-none ${on ? "translate-x-5" : ""}`} />
            </span>
          </button>
        </span>
      )}
    </div>
  );
}

export function MeetingPanel({ call }: { call: LiveCall }) {
  const { user } = useAuth();
  const confirm = useConfirm();
  const meeting = call.meeting;
  // Drop, Leave and End need calls.meetings (the API refuses otherwise); without it the panel is a list to read.
  const canAct = useQuery(liveCallOptionsQuery(call.tenant_id)).data?.can_meet === true;
  const act = useMutation({
    mutationFn: (run: () => Promise<unknown>) => run(),
    meta: { handlesErrors: true },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (!meeting) return null;

  const people = meeting.people;
  const live = people.filter((p) => p.state === "in" || p.state === "ringing").length;
  const end = async () => {
    const ok = await confirm({
      title: "End the meeting?",
      description: "Everyone is hung up on, including the caller.",
      confirmLabel: "End meeting",
      cancelLabel: "Keep going",
      destructive: true,
    });
    if (ok) act.mutate(() => endMeeting(call));
  };

  return (
    <section aria-label="Meeting" className="grid gap-3">
      <ul aria-label="People in the meeting" className="grid gap-2">
        {people.map((person) => {
          const active = person.state === "in" || person.state === "ringing";
          const mine = person.state === "in" && user?.id != null && person.user_id === user.id;
          return (
            <li key={person.id} className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2">
              <div className="min-w-0">
                <p className="text-sm font-medium [overflow-wrap:anywhere]">{person.label}</p>
                <p className="text-xs text-muted-foreground">{stateText(person)}</p>
              </div>
              {!canAct ? null : mine ? (
                <Button type="button" variant="outline" className="min-h-11 shrink-0" disabled={act.isPending} onClick={() => act.mutate(() => leaveMeeting(call))}>
                  Leave
                </Button>
              ) : active ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-11 shrink-0"
                  aria-label={`Drop ${person.label}`}
                  disabled={act.isPending}
                  onClick={() => act.mutate(() => dropFromMeeting(call, person.id))}
                >
                  Drop
                </Button>
              ) : null}
            </li>
          );
        })}
      </ul>
      <NotesSwitch call={call} on={meeting.notes === true} canAct={canAct} />
      <div className="grid gap-3 sm:flex sm:flex-wrap sm:items-start">
        <AddSomeone call={call} full={live >= meeting.max_people} />
        {canAct && <Button type="button" variant="destructive" className="min-h-11 w-full sm:w-auto" disabled={act.isPending} onClick={() => void end()}>
          End meeting
        </Button>}
      </div>
    </section>
  );
}
