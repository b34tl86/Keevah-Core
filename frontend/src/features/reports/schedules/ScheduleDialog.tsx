// Create or change a scheduled report email: when, to whom, and as a link or an attachment. It stays open, and takes
// no second press, until the server has answered; its refusals sit under the field they name.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type ReactNode } from "react";
import { useUser } from "@/auth/auth";
import { InfoTip } from "@/components/common/InfoTip";
import { Segmented } from "@/components/common/Segmented";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { can } from "@/lib/capabilities";
import { errorMessage } from "@/lib/errors";
import { pluralize } from "@/lib/format";
import type { ReportTemplate } from "../templates";
import { changeSchedule, createSchedule, recipientsQuery, scheduleKeys } from "./api";
import type { Delivery, Every, Schedule, ScheduleChange, ScheduleFormat } from "./types";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MONTH_DAYS = Array.from({ length: 28 }, (_, i) => i + 1);
const MONTHLY_ONLY = "A report on this month or last month can only be sent monthly.";

type Place = "send" | "to" | "as";
/** Which field a server refusal is about, from its words; anything else sits above the buttons. */
function placeOf(message: string): Place | null {
  if (/monthly|fixed dates/i.test(message)) return "send";
  if (/^Attachments need/i.test(message)) return "as";
  if (/can't open this template|Choose |Sending it to others|at least one person/i.test(message)) return "to";
  return null;
}

export interface ScheduleDialogProps {
  template: ReportTemplate;
  /** Given, the dialog changes this schedule; otherwise it makes a new one. */
  schedule?: Schedule;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** An operator working in one organisation names it; everyone else's requests go to their own. */
  tenantId?: number | null;
}

export function ScheduleDialog(props: ScheduleDialogProps) {
  const [pending, setPending] = useState(false);
  return (
    <Dialog open={props.open} onOpenChange={(next) => !(pending && !next) && props.onOpenChange(next)}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        <ScheduleForm {...props} onPending={setPending} />
      </DialogContent>
    </Dialog>
  );
}

function Hint({ id, children }: { id?: string; children: ReactNode }) {
  return <p id={id} className="text-sm text-muted-foreground">{children}</p>;
}

function ScheduleForm({ template, schedule, onOpenChange, tenantId = null, onPending }: ScheduleDialogProps & { onPending: (pending: boolean) => void }) {
  const id = useId();
  const user = useUser();
  const queryClient = useQueryClient();
  const recipients = useQuery(recipientsQuery(template.id, tenantId));
  const options = recipients.data;
  const canShare = can(user, "reports.share");
  const canExport = can(user, "reports.export");

  const range = template.filters?.range;
  const monthlyOnly = range === "this_month" || range === "last_month";
  const [every, setEvery] = useState<Every>(schedule?.every ?? (monthlyOnly ? "month" : "day"));
  const [weekday, setWeekday] = useState(schedule?.weekday ?? 0);
  const [monthday, setMonthday] = useState(schedule?.monthday ?? 1);
  const [at, setAt] = useState(schedule?.at ?? "08:00");
  const [picked, setPicked] = useState<number[] | null>(schedule ? schedule.recipients.map((r) => r.membership_id) : null);
  const [delivery, setDelivery] = useState<Delivery>(schedule?.delivery ?? "link");
  const [format, setFormat] = useState<ScheduleFormat>(schedule?.format ?? "pdf");
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false); // a second press can arrive before the first one's render disables the button

  const everyNow: Every = monthlyOnly ? "month" : every;
  // Without Share, the only person is yourself; the server decides who is listed, and this keeps to it.
  const people = (options?.people ?? []).filter((p) => canShare || p.is_you);
  const you = people.find((p) => p.is_you);
  // A stored recipient the server no longer lists (switched off, or gone) can't be shown or saved: they're taken off.
  const listed = options ? new Set(options.people.map((p) => p.membership_id)) : null;
  const chosen = picked ? picked.filter((p) => listed === null || listed.has(p)) : you ? [you.membership_id] : [];
  const takenOff = listed && schedule ? schedule.recipients.filter((r) => !listed.has(r.membership_id)).length : 0;

  const attachmentBlocked = !canExport
    ? "Attachments need Download reports."
    : options && !options.attachments_allowed
      ? "No email domains are allowed for attachments yet, so it sends a link."
      : null;
  const attachmentsOff = attachmentBlocked !== null || options === undefined;
  const deliveryNow: Delivery = attachmentBlocked !== null ? "link" : delivery;

  const mutation = useMutation({
    mutationFn: (body: ScheduleChange) =>
      schedule ? changeSchedule(schedule.id, body, tenantId) : createSchedule({ ...body, template_id: template.id }, tenantId),
    meta: { handlesErrors: true },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.all });
      onPending(false);
      onOpenChange(false);
    },
    onError: (failure) => {
      inFlight.current = false;
      onPending(false);
      setError(errorMessage(failure));
    },
  });
  const busy = mutation.isPending;

  const submit = () => {
    if (inFlight.current) return;
    if (chosen.length === 0) {
      setError("Choose at least one person.");
      return;
    }
    inFlight.current = true;
    onPending(true);
    setError(null);
    mutation.mutate({ every: everyNow, at, weekday, monthday, delivery: deliveryNow, format, recipients: chosen });
  };

  const place = error ? placeOf(error) : null;
  const under = (where: Place) => (place === where && error ? <p role="alert" className="text-sm text-destructive">{error}</p> : null);
  // The schedule's organisation, which for an operator isn't their own
  const zone = schedule?.time_zone ?? options?.time_zone;
  const title = schedule ? "Change the scheduled email" : "Schedule an email";

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
      noValidate
      className="grid gap-4"
    >
      <DialogHeader>
        <DialogTitle className="wrap-anywhere">{title}</DialogTitle>
      </DialogHeader>

      <div className="space-y-2">
        <Segmented<Every>
          name={`${id}-every`}
          legend="Send"
          value={everyNow}
          onChange={setEvery}
          choices={[
            { value: "day", label: "Daily", disabled: monthlyOnly },
            { value: "week", label: "Weekly", disabled: monthlyOnly },
            { value: "month", label: "Monthly" },
          ]}
        />
        {monthlyOnly && <Hint>{MONTHLY_ONLY}</Hint>}
        {under("send")}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        {everyNow === "week" && (
          <Field>
            <FieldLabel htmlFor={`${id}-weekday`}>On</FieldLabel>
            <NativeSelect id={`${id}-weekday`} value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
              {WEEKDAYS.map((day, i) => <option key={day} value={i}>{day}</option>)}
            </NativeSelect>
          </Field>
        )}
        {everyNow === "month" && (
          <Field>
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor={`${id}-monthday`}>On day</FieldLabel>
              <InfoTip label="the day of the month">Up to the 28th, so every month has it.</InfoTip>
            </div>
            <NativeSelect id={`${id}-monthday`} value={monthday} onChange={(e) => setMonthday(Number(e.target.value))}>
              {MONTH_DAYS.map((day) => <option key={day} value={day}>{day}</option>)}
            </NativeSelect>
          </Field>
        )}
        <Field>
          <FieldLabel htmlFor={`${id}-at`}>At</FieldLabel>
          <Input id={`${id}-at`} type="time" required value={at} onChange={(e) => setAt(e.target.value)} aria-describedby={`${id}-zone`} />
          <Hint id={`${id}-zone`}>{zone ? `In ${zone}, ${options?.organisation ?? "the organisation"}'s time zone.` : "In the organisation's time zone."}</Hint>
        </Field>
      </div>

      <FieldSet>
        <FieldLegend variant="label">To</FieldLegend>
        {options === undefined && !recipients.isError && <Hint>Loading people…</Hint>}
        {recipients.isError && (
          <p role="alert" className="flex flex-wrap items-center gap-x-2 text-sm text-destructive">
            Couldn't load the people.
            <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={() => void recipients.refetch()}>
              Try again
            </Button>
          </p>
        )}
        {people.map((person) => {
          const box = `${id}-person-${person.membership_id}`;
          const blocked = !person.can_open;
          return (
            <div key={person.membership_id} className="flex min-h-11 items-start gap-2 sm:min-h-0">
              <Checkbox
                id={box}
                checked={chosen.includes(person.membership_id)}
                disabled={(blocked && !chosen.includes(person.membership_id)) || busy}
                aria-describedby={blocked ? `${box}-why` : undefined}
                onCheckedChange={(on) =>
                  setPicked(on === true ? [...chosen.filter((x) => x !== person.membership_id), person.membership_id]
                    : chosen.filter((x) => x !== person.membership_id))
                }
              />
              <div className="min-w-0">
                <FieldLabel htmlFor={box} className="flex-wrap gap-x-2 font-normal wrap-anywhere">
                  <span>{person.is_you ? `${person.name} (you)` : person.name}</span>
                  {person.email && <span className="text-muted-foreground">{person.email}</span>}
                </FieldLabel>
                {blocked && <Hint id={`${box}-why`}>Can&apos;t open this template</Hint>}
              </div>
            </div>
          );
        })}
        {takenOff > 0 && <Hint>{`${pluralize(takenOff, "person", "people")} who can no longer receive this will be taken off.`}</Hint>}
        {!canShare && <Hint>Sending it to others needs Share report templates.</Hint>}
        {under("to")}
      </FieldSet>

      <div className="space-y-2">
        <Segmented<Delivery>
          name={`${id}-delivery`}
          legend="As"
          value={deliveryNow}
          onChange={setDelivery}
          choices={[
            { value: "link", label: "A link" },
            { value: "attachment", label: "An attachment", disabled: attachmentsOff },
          ]}
        />
        {attachmentBlocked ? (
          <Hint>{attachmentBlocked}</Hint>
        ) : (
          <Hint>
            Only people with Download reports whose address is at an allowed domain get the file. Everyone else gets a link. Caller numbers are always masked in the file.
          </Hint>
        )}
        {under("as")}
      </div>

      {deliveryNow === "attachment" && (
        <Segmented<ScheduleFormat>
          name={`${id}-format`}
          legend="File"
          value={format}
          onChange={setFormat}
          choices={[{ value: "pdf", label: "PDF" }, { value: "xlsx", label: "Excel" }, { value: "csv", label: "CSV" }]}
        />
      )}

      {place === null && <FormError message={error} />}

      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        <Button type="submit" disabled={busy}>
          {busy && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {busy ? "Saving…" : "Save schedule"}
        </Button>
      </DialogFooter>
    </form>
  );
}
