// "Send to…" on a call in progress: the receptionist picks a department or person, their extension rings while the
// caller holds, and the caller is connected once someone answers. Nobody answers: Keeva takes a message.
import { useMutation, useQuery } from "@tanstack/react-query";
import { ChevronDownIcon, PhoneForwardedIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { liveCallOptionsQuery } from "@/features/dashboard/api";
import { request } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { humanize } from "@/lib/format";
import type { LiveCall, LiveCallDestination } from "@/types/api";

/** The ring time plus Keeva's handover line and the bridge: the backend answers once it knows. */
const SEND_TIMEOUT_MS = 180_000;

interface SendResult {
  result: "put_through" | "no_answer";
  extension: string;
}

const sendOn = (call: LiveCall, extension: string) =>
  request<SendResult>(`/api/live-calls/${encodeURIComponent(call.call_uuid)}/send-on`, {
    method: "POST",
    query: { tenant_id: call.tenant_id },
    body: { extension },
    timeoutMs: SEND_TIMEOUT_MS,
  });

const label = (d: LiveCallDestination) => (d.kind === "department" ? humanize(d.name) : d.name);

/** Shown when the organisation allows it and this person may (calls.take_over): the departments and people the API
 * lists for the call's organisation. */
export function SendOn({ call }: { call: LiveCall }) {
  const options = useQuery(liveCallOptionsQuery(call.tenant_id));
  const [chosen, setChosen] = useState<LiveCallDestination | null>(null);
  const send = useMutation({
    mutationFn: (to: LiveCallDestination) => sendOn(call, to.extension),
    meta: { handlesErrors: true },
    onSuccess: ({ result }, to) => {
      if (result === "put_through") toast.success(`The caller is through to ${label(to)}`);
      else toast.info(`Nobody answered ${label(to)}. Keeva is back with the caller and will take a message.`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const destinations = options.data?.destinations ?? [];
  if (!destinations.length) return null;
  const departments = destinations.filter((d) => d.kind === "department");
  const people = destinations.filter((d) => d.kind === "person");
  const blocked = send.isPending || Boolean(call.taken_by) || call.status === "transferring";

  const items = (list: LiveCallDestination[]) =>
    list.map((d) => (
      <DropdownMenuItem key={`${d.kind}-${d.name}-${d.extension}`} onSelect={() => setChosen(d)}>
        {label(d)}
        <span className="ml-auto pl-4 text-xs text-muted-foreground tabular-nums">ext {d.extension}</span>
      </DropdownMenuItem>
    ));

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="outline" data-action="send-on" className="w-full sm:w-auto" disabled={blocked}>
            {send.isPending ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <PhoneForwardedIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {send.isPending ? "Ringing…" : "Send to…"}
            <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-56">
          {departments.length > 0 && (
            <DropdownMenuGroup>
              <DropdownMenuLabel>Departments</DropdownMenuLabel>
              {items(departments)}
            </DropdownMenuGroup>
          )}
          {people.length > 0 && (
            <DropdownMenuGroup>
              <DropdownMenuLabel>People</DropdownMenuLabel>
              {items(people)}
            </DropdownMenuGroup>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <AlertDialog open={chosen !== null} onOpenChange={(open) => !open && setChosen(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{chosen ? `Send this call to ${label(chosen)}?` : "Send this call?"}</AlertDialogTitle>
            <AlertDialogDescription>
              Keeva tells the caller she's putting them through, and extension {chosen?.extension} rings. The caller is
              connected once someone answers; if nobody does, Keeva comes back and offers to take a message.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep with Keeva</AlertDialogCancel>
            <AlertDialogAction onClick={() => chosen && send.mutate(chosen)}>
              Send to {chosen ? label(chosen) : ""}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
