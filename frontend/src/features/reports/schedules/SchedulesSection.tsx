// The scheduled emails of one template: a hairline list, each with its state and its actions.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { pluralize } from "@/lib/format";
import { cn } from "cn";
import type { ReportTemplate } from "../templates";
import { deleteSchedule, pauseSchedule, resumeSchedule, scheduleKeys, schedulesQuery, sendScheduleNow } from "./api";
import { ScheduleDialog } from "./ScheduleDialog";
import type { Schedule } from "./types";
import { cadenceText, FORMAT_TEXT, nextRunText, PAUSE_TEXT, REASON_TEXT } from "./words";

const SENDING = "Sending within a minute.";

/** "Last sent" when anything went; otherwise "Last run", with why nothing went when the server says. */
function lastRun(run: NonNullable<Schedule["last_run"]>, zone: string): string {
  const stamp = /(?:Z|[+-]\d\d:?\d\d)$/.test(run.at) ? run.at : `${run.at}Z`; // the server's stamps are UTC, unmarked
  const date = new Intl.DateTimeFormat("en-GB", { timeZone: zone, day: "numeric", month: "short" }).format(new Date(stamp));
  const failed = run.failed > 0 ? `, ${run.failed} failed` : "";
  if (run.sent > 0) return `Last sent ${date}: ${run.sent} sent, ${run.skipped} skipped${failed}`;
  const why = (run.status === "failed" || run.status === "skipped") && run.reason ? REASON_TEXT[run.reason] : undefined;
  return `Last run ${date}: ${why ?? `nothing sent, ${run.skipped} skipped${failed}`}`;
}

export function SchedulesSection({ template, tenantId = null }: { template: ReportTemplate; tenantId?: number | null }) {
  const headingId = useId();
  const schedules = useQuery(schedulesQuery(template.id, tenantId));
  const [editing, setEditing] = useState<Schedule | null>(null);
  const list = schedules.data ?? [];

  return (
    <section aria-labelledby={headingId} className="space-y-2 print:hidden">
      <h2 id={headingId} className="text-base font-semibold">Scheduled emails</h2>
      {schedules.isError && <p role="alert" className="text-sm text-destructive">Couldn&apos;t load the scheduled emails.</p>}
      {schedules.isSuccess && list.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing is scheduled. Use Schedule an email to send this report on a timetable.</p>
      )}
      {list.length > 0 && (
        <ul className="divide-y border-y">
          {list.map((schedule) => (
            <ScheduleRow key={schedule.id} schedule={schedule} template={template} tenantId={tenantId} onEdit={() => setEditing(schedule)} />
          ))}
        </ul>
      )}
      {editing && (
        <ScheduleDialog
          template={template}
          schedule={editing}
          tenantId={tenantId}
          open
          onOpenChange={(next) => !next && setEditing(null)}
        />
      )}
    </section>
  );
}

function ScheduleRow({ schedule, template, tenantId, onEdit }: {
  schedule: Schedule; template: ReportTemplate; tenantId: number | null; onEdit: () => void;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [said, setSaid] = useState<{ text: string; failed: boolean } | null>(null);
  const active = schedule.status === "active";
  const cadence = cadenceText(schedule);
  const justYou = schedule.recipients.length === 1 && schedule.recipients[0]?.is_you === true;

  const run = useMutation({
    mutationFn: ({ act }: { act: () => Promise<unknown>; done?: string }) => act(),
    meta: { handlesErrors: true },
    onSuccess: (_result, { done }) => {
      setSaid(done ? { text: done, failed: false } : null);
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.all });
    },
    onError: (error) => setSaid({ text: errorMessage(error), failed: true }),
  });
  const go = (act: () => Promise<unknown>, done?: string) => {
    setSaid(null);
    run.mutate({ act, done });
  };

  const remove = async () => {
    const ok = await confirm({
      title: `Delete the ${cadence.toLowerCase()} email of ${template.name}`,
      description: "It stops for everyone it goes to. This can't be undone.",
      confirmLabel: "Delete schedule",
      destructive: true,
    });
    if (ok) go(() => deleteSchedule(schedule.id, tenantId));
  };

  const resumeLabel = schedule.paused_reason === "template_changed" ? "Check and resume" : "Resume";
  const status = said ?? (schedule.send_now_pending ? { text: SENDING, failed: false } : null);
  const small = "max-md:min-h-11";

  return (
    <li className="flex flex-col gap-3 py-3 md:flex-row md:items-start md:justify-between">
      <div className="min-w-0 space-y-1">
        <p className="font-medium wrap-anywhere">{cadence}</p>
        <p className="text-sm text-muted-foreground">
          {justYou ? "To you" : `To ${pluralize(schedule.recipients.length, "person", "people")}`}
          {" · "}
          {schedule.delivery === "link" ? "As a link" : `As ${FORMAT_TEXT[schedule.format]} attachments`}
        </p>
        <p className="flex flex-wrap items-center gap-x-2 text-sm">
          <span aria-hidden="true" className={cn("size-2 shrink-0 rounded-full", active ? "bg-tone-success-fg" : "bg-tone-warning-fg")} />
          {active ? (
            <>
              <span className="font-medium">Active</span>
              {schedule.next_run_at && <span className="text-muted-foreground">{nextRunText(schedule.next_run_at, schedule.time_zone)}</span>}
            </>
          ) : (
            <span>{schedule.paused_reason ? PAUSE_TEXT[schedule.paused_reason] : "Paused"}</span>
          )}
        </p>
        {schedule.last_run && <p className="text-sm text-muted-foreground">{lastRun(schedule.last_run, schedule.time_zone)}</p>}
        <p role={status?.failed ? "alert" : "status"} className={cn("text-sm", status?.failed ? "text-destructive" : "text-muted-foreground")}>
          {status?.text}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" className={small} onClick={onEdit}>Edit</Button>
        {active && (
          <Button variant="outline" size="sm" className={small} disabled={run.isPending || schedule.send_now_pending}
            onClick={() => go(() => sendScheduleNow(schedule.id, tenantId), SENDING)}>
            Send now
          </Button>
        )}
        {active ? (
          <Button variant="outline" size="sm" className={small} disabled={run.isPending} onClick={() => go(() => pauseSchedule(schedule.id, tenantId))}>
            Pause
          </Button>
        ) : (
          <Button variant="outline" size="sm" className={small} disabled={run.isPending} onClick={() => go(() => resumeSchedule(schedule.id, tenantId))}>
            {resumeLabel}
          </Button>
        )}
        <Button variant="outline" size="sm" className={cn(small, "text-destructive")} disabled={run.isPending} onClick={() => void remove()}>
          Delete…
        </Button>
      </div>
    </li>
  );
}
