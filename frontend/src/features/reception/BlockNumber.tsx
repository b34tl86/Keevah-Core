// "Block number" on a live call: a spam caller's number goes on the organisation's block list (issue #35), so later
// calls from it are stopped. The call in progress carries on: Keeva is still with the caller.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BanIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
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
import { blockingApi, blockingKeys } from "@/features/call-blocking/api";
import { can } from "@/lib/capabilities";
import { ApiError, errorMessage } from "@/lib/errors";
import { dialable, formatPhone } from "@/lib/phone";
import type { LiveCall } from "@/types/api";

/** Shown to people who may block callers (calls.block) when the call has a number to block. A staff extension or a
 * saved contact is refused by the server, with its reason. */
export function BlockNumber({ call }: { call: LiveCall }) {
  const user = useUser();
  const client = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const number = call.caller_id ? dialable(call.caller_id) : null;
  const block = useMutation({
    mutationFn: () =>
      blockingApi.add(call.tenant_id, {
        list: "block",
        kind: "number",
        number: number ?? "",
        note: "Blocked from a live call",
      }),
    meta: { handlesErrors: true },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: blockingKeys.all });
      toast.success(`${formatPhone(call.caller_id)} is blocked. This call carries on.`);
    },
    onError: (error) =>
      toast.error(error instanceof ApiError ? (error.fieldErrors.number ?? error.message) : errorMessage(error)),
  });

  if (!can(user, "calls.block") || !number) return null;
  return (
    <>
      <Button type="button" variant="ghost" data-action="block" disabled={block.isPending} onClick={() => setConfirming(true)}>
        <BanIcon data-icon="inline-start" aria-hidden="true" />
        Block number
      </Button>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Block {formatPhone(call.caller_id)}?</AlertDialogTitle>
            <AlertDialogDescription>
              Later calls from this number are stopped before they reach Keeva. This call carries on. You can unblock
              the number under Blocked numbers.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Don't block</AlertDialogCancel>
            <AlertDialogAction onClick={() => block.mutate()}>Block number</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
