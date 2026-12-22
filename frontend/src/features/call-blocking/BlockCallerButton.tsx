// Block this number (issue #35): puts a call's caller on its organisation's blocklist, after a confirmation. Shown to
// people with calls.block, on calls that showed a number and weren't blocked already. Unblocking is in Settings →
// Blocked numbers.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BanIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { callLogKeys } from "@/features/call-logs/api";
import { can } from "@/lib/capabilities";
import { ApiError, errorMessage } from "@/lib/errors";
import { formatPhone } from "@/lib/phone";
import type { CallLog } from "@/types/api";
import { blockingApi, blockingKeys } from "./api";

/** A caller ID with no digits ("anonymous", "unknown") can't be blocked. */
const hasNumber = (callerId: string) => /\d{3}/.test(callerId.replace(/\D/g, ""));

export function BlockCallerButton({ call, compact = false, className }: { call: CallLog; compact?: boolean; className?: string }) {
  const user = useUser();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  // Toasts sit outside the call's sheet (a modal), so the outcome is announced here too.
  const [announcement, setAnnouncement] = useState("");
  const block = useMutation({
    mutationFn: () => blockingApi.blockCaller(call.id, call.tenant_id),
    meta: { handlesErrors: true },
    onSuccess: (entry) => {
      const said = `${entry.number} blocked. Their calls won't reach the receptionist.`;
      toast.success(said);
      setAnnouncement(said);
      void queryClient.invalidateQueries({ queryKey: blockingKeys.all });
      void queryClient.invalidateQueries({ queryKey: callLogKeys.all });
    },
    onError: (error) => {
      const said = error instanceof ApiError ? (error.fieldErrors.number ?? error.message) : errorMessage(error);
      toast.error(said);
      setAnnouncement(said);
    },
  });
  if (!can(user, "calls.block") || call.disposition === "blocked" || !hasNumber(call.caller_id)) return null;
  const number = formatPhone(call.caller_id);
  const onClick = async () => {
    setAnnouncement("");
    const ok = await confirm({
      title: `Block ${number}?`,
      description:
        "Calls from this number won't reach the receptionist and won't count as AI usage. You can unblock it in Settings → Blocked numbers.",
      confirmLabel: "Block",
      destructive: true,
    });
    if (ok) block.mutate();
  };
  return (
    <>
      <Button
        variant="outline"
        size={compact ? "icon" : "sm"}
        className={cn(compact && "relative z-10 size-6 rounded-full", className)}
        disabled={block.isPending}
        aria-label={compact ? `Block ${number}` : undefined}
        title={compact ? `Block ${number}` : undefined}
        onClick={() => void onClick()}
      >
        <BanIcon data-icon={compact ? undefined : "inline-start"} className={compact ? "size-3.5" : undefined} aria-hidden="true" />
        {compact ? <span className="sr-only">Block</span> : "Block this number"}
      </Button>
      <span role="status" className="sr-only">
        {announcement}
      </span>
    </>
  );
}
