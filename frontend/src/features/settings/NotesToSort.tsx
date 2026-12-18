import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useConfirm } from "@/components/common/confirm";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { tenantApi, tenantKeys } from "@/features/tenants/api";
import { errorMessage } from "@/lib/errors";
import type { NotesToSort as Row } from "@/types/api";
import { SEND_NOTES_LABELS } from "./settings-form";

/**
 * Departments still sending call notes to an address from before #74 that matches nobody on the staff directory. Call
 * notes are set for each person now, so each address is sorted out once: give it to the person it belongs to in the
 * Staff directory (it moves to them when that's saved), or stop it here. Until then, nothing stops arriving.
 */
export function NotesToSort({ tenantId, rows, canChange }: { tenantId: number; rows: Row[]; canChange: boolean }) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const stop = useMutation({
    mutationFn: (department: string) => tenantApi.update(tenantId, { stop_department_notes: [department] }),
    onSuccess: (updated) => {
      queryClient.setQueryData(tenantKeys.detail(tenantId), updated);
      toast.success("That address won't get call notes any more.");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  if (!rows.length) return null;

  const stopOne = async (row: Row) => {
    const ok = await confirm({
      title: `Stop call notes to ${row.email}?`,
      description: `Calls put through to ${row.department.replace(/_/g, " ")} will no longer send notes to this address. People in the Staff directory set to get notes still do.`,
      confirmLabel: "Stop sending",
      destructive: true,
    });
    if (ok) stop.mutate(row.department);
  };

  return (
    <Alert>
      <AlertTitle>Call notes now go to people</AlertTitle>
      <AlertDescription>
        <p>
          Each person in the Staff directory has their own Send notes setting. These department addresses don't match
          anyone there, so they still get notes for now. Add the address to the person it belongs to in the Staff
          directory, or stop it.
        </p>
        <ul className="mt-3 space-y-2">
          {rows.map((row) => (
            <li key={row.department} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <span className="min-w-0">
                <span className="font-medium text-foreground">{row.department.replace(/_/g, " ")}</span>
                <span className="mx-1.5" aria-hidden="true">
                  ·
                </span>
                <span className="break-all">{row.email}</span>
                <span className="ml-1.5 text-xs">({SEND_NOTES_LABELS[row.send_notes]})</span>
              </span>
              {canChange && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={stop.isPending}
                  aria-label={`Stop call notes to ${row.email} for ${row.department.replace(/_/g, " ")}`}
                  onClick={() => void stopOne(row)}
                >
                  Stop sending
                </Button>
              )}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}
