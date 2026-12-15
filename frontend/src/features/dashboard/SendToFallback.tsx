// "Send to fallback" on a call in progress (issue #16): Keeva tells the caller she's putting them through, the fallback
// extension rings while they hold, and they're connected once someone answers. Nobody answers: Keeva takes a message.
import { useMutation, useQuery } from "@tanstack/react-query";
import { PhoneForwardedIcon } from "lucide-react";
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
import { Spinner } from "@/components/ui/spinner";
import { request } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import type { LiveCall } from "@/types/api";
import { liveCallOptionsQuery } from "./api";

/** The ring time plus Keeva's handover line and the bridge: the backend answers once it knows. */
const TAKE_OVER_TIMEOUT_MS = 180_000;

interface TakeOverResult {
  result: "put_through" | "no_answer";
  extension: string;
}

const sendToFallback = (call: LiveCall) =>
  request<TakeOverResult>(`/api/live-calls/${encodeURIComponent(call.call_uuid)}/transfer-fallback`, {
    method: "POST",
    query: { tenant_id: call.tenant_id },
    timeoutMs: TAKE_OVER_TIMEOUT_MS,
  });

/** Shown when the organisation allows it, it has a fallback extension, and this person may (calls.take_over): the
 * options the API gives for the call's organisation. */
export function SendToFallback({ call }: { call: LiveCall }) {
  const options = useQuery(liveCallOptionsQuery(call.tenant_id));
  const [confirming, setConfirming] = useState(false);
  const send = useMutation({
    mutationFn: () => sendToFallback(call),
    meta: { handlesErrors: true },
    onSuccess: ({ result, extension }) => {
      if (result === "put_through") toast.success(`The caller is through to extension ${extension}`);
      else toast.info(`Nobody answered extension ${extension}. Keeva is back with the caller and will take a message.`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const extension = options.data?.fallback_extension;
  // The fallback is your own phone: it would only be a second "Take call", so it isn't offered.
  if (!options.data?.can_send_to_fallback || !extension || extension === options.data.extension) return null;
  const someoneElse = call.taken_by && !send.isPending;

  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        data-action="fallback"
        title={`Rings extension ${extension}`}
        className="w-full sm:w-auto"
        disabled={send.isPending || Boolean(someoneElse) || call.status === "transferring"}
        onClick={() => setConfirming(true)}
      >
        {send.isPending ? (
          <Spinner data-icon="inline-start" aria-hidden="true" />
        ) : (
          <PhoneForwardedIcon data-icon="inline-start" aria-hidden="true" />
        )}
        {send.isPending ? `Ringing extension ${extension}…` : "Send to fallback"}
      </Button>
      <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
        {send.isPending
          ? "Keeva has told the caller she's putting them through. They're connected once someone answers."
          : someoneElse
            ? `${call.taken_by} is putting this call through.`
            : null}
      </p>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Send this call to the fallback extension?</AlertDialogTitle>
            <AlertDialogDescription>
              Keeva tells the caller she's putting them through, and extension {extension} rings. The caller is
              connected once someone answers; if nobody does, Keeva comes back and offers to take a message.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep with Keeva</AlertDialogCancel>
            <AlertDialogAction onClick={() => send.mutate()}>Send to {extension}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
