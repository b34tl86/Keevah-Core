import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { callLogKeys, markReturned } from "@/features/call-logs/api";
import { dashboardKeys } from "@/features/dashboard/api";

type Call = { id: number; tenant_id: number };

/** The "Marked as returned" toast with Undo, which puts the message back and then runs `refresh`. */
export function toastMarkedReturned(call: Call, refresh: () => unknown) {
  toast("Marked as returned", {
    action: {
      label: "Undo",
      onClick: () => {
        void markReturned(call.id, false, call.tenant_id)
          .then(refresh)
          .catch(() => toast.error("Couldn't undo. Try again from the call's page."));
      },
    },
  });
}

/** Marks a call's message as returned, with the toast and Undo; rejects (after its own error toast) if it fails. */
export function useMarkReturned() {
  const queryClient = useQueryClient();
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
    return queryClient.invalidateQueries({ queryKey: callLogKeys.all });
  };
  return async (call: Call): Promise<void> => {
    try {
      await markReturned(call.id, true, call.tenant_id);
    } catch (error) {
      toast.error("Couldn't mark it as returned. Try again.");
      throw error;
    }
    toastMarkedReturned(call, refresh);
    await refresh();
  };
}
