// An organisation's Danger zone, at the foot of its edit view (super admins only; the API refuses everyone else):
// clear its history, or remove it for good. Each asks for the organisation's name first.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { ConfirmByName, DangerRow, DangerZoneCard } from "@/components/common/danger-zone";
import { Button } from "@/components/ui/button";
import { backupsQuery } from "@/features/system/api";
import { LEAVE_WITHOUT_ASKING } from "@/hooks/use-unsaved-changes";
import { isStatus } from "@/lib/errors";
import { possessive } from "@/lib/wording";
import type { BackupStatus, Tenant } from "@/types/api";
import { tenantApi, tenantKeys } from "./api";
import { clearedMessage, dropFromLists, forgetOrganisation, refreshAfterClear } from "./erase";

/**
 * What earlier backups still hold after an erase. BACKUP_KEEP is a count of archives, and old ones go only as newer
 * ones replace them; before the settings are read (or when they can't be), it's said without a number.
 */
function backupsNote(status: BackupStatus | undefined): string {
  if (!status) return "Earlier nightly backups, if any, keep a copy until they're replaced.";
  if (!status.configured) return "Nightly backups aren't set up, so no backup keeps a copy.";
  return status.keep === 1
    ? "Earlier nightly backups keep a copy until the last backup has been replaced."
    : `Earlier nightly backups keep a copy until the last ${status.keep} backups have been replaced.`;
}

export function DangerZone({ tenant }: { tenant: Tenant }) {
  // Asked for with the page, so the dialogs open with the number already in them.
  const backups = useQuery(backupsQuery());
  const note = backupsNote(backups.data);
  return (
    <DangerZoneCard id="danger-zone">
      <ClearHistory tenant={tenant} backupsNote={note} />
      <RemoveOrganisation tenant={tenant} backupsNote={note} />
    </DangerZoneCard>
  );
}

function ClearHistory({ tenant, backupsNote }: { tenant: Tenant; backupsNote: string }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  // Said once the dialog has gone: while it is open, the rest of the page is hidden from screen readers.
  const afterClose = useRef<string | null>(null);

  const clear = useMutation({
    mutationFn: (confirmName: string) => tenantApi.clearHistory(tenant.id, confirmName),
    meta: { handlesErrors: true },
    onSuccess: ({ erased }) => {
      refreshAfterClear(queryClient, tenant.id);
      afterClose.current = clearedMessage(erased);
      setOpen(false);
    },
  });

  const onOpenChange = (next: boolean) => {
    if (next) {
      clear.reset();
      setAnnouncement("");
    }
    setOpen(next);
  };

  return (
    <DangerRow
      title="Clear history"
      action={
        <ConfirmByName
          open={open}
          onOpenChange={onOpenChange}
          trigger={<Button variant="destructive">Clear history…</Button>}
          title={`Clear ${possessive(tenant.name)} history?`}
          consequence="Its calls, transcripts, messages, Couldn't answer questions, usage figures, test calls, report downloads and report templates that save a caller number are erased for good; its settings, users and knowledge stay."
          notes={["On its setup checklist, “Test call completed” goes back to “To do”.", backupsNote]}
          nameLabel="Type the organisation's name to confirm"
          confirmLabel="Clear history"
          name={tenant.name}
          pending={clear.isPending}
          error={clear.error}
          onConfirm={(confirmName) => clear.mutate(confirmName)}
          onEdit={() => clear.reset()}
          onCloseAutoFocus={() => {
            if (afterClose.current === null) return;
            setAnnouncement(afterClose.current);
            afterClose.current = null;
          }}
        />
      }
    >
      <p className="max-w-[65ch] text-muted-foreground">
        Erase this organisation's calls, transcripts, messages, Couldn't answer questions, usage figures, test calls,
        report downloads and report templates that save a caller number. Its settings, users and knowledge stay. This
        can't be undone.
      </p>
      {/* Always there, so the first result is announced too; an empty one takes no room. */}
      <div role="status">{announcement && <p className="font-medium">{announcement}</p>}</div>
    </DangerRow>
  );
}

function RemoveOrganisation({ tenant, backupsNote }: { tenant: Tenant; backupsNote: string }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const stillOnId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const stillOnLine = useRef<HTMLParagraphElement>(null);
  // The saved state, not the form's: an unsaved untick hasn't switched anything off yet.
  const on = tenant.is_active;

  const remove = useMutation({
    mutationFn: async (confirmName: string) => {
      try {
        await tenantApi.remove(tenant.id, confirmName);
      } catch (error) {
        // Already gone: an earlier try finished on the server after this page had stopped waiting for it.
        if (!isStatus(error, 404)) throw error;
      }
    },
    meta: { handlesErrors: true },
    onSuccess: async () => {
      dropFromLists(queryClient, tenant.id);
      // Back to the list, which names no organisation: the settings picker no longer has one chosen, and Reception
      // settings opens the first by itself. Unsaved edits to its settings don't hold that up; there's nothing left
      // to save them to.
      await navigate("/settings/organisations", { state: LEAVE_WITHOUT_ASKING });
      forgetOrganisation(queryClient, tenant.id);
      toast.success(`${tenant.name} was removed.`);
    },
    onError: (error) => {
      // Switched back on since this page loaded: show it as it is now, so Remove is off again with the reason.
      if (isStatus(error, 409)) void queryClient.invalidateQueries({ queryKey: tenantKeys.detail(tenant.id) });
    },
  });

  const onOpenChange = (next: boolean) => {
    if (next) remove.reset();
    setOpen(next);
  };

  return (
    <DangerRow
      title="Remove organisation"
      action={
        <ConfirmByName
          open={open}
          onOpenChange={onOpenChange}
          trigger={
            <Button ref={trigger} variant="destructive" disabled={on} aria-describedby={on ? stillOnId : undefined}>
              Remove organisation…
            </Button>
          }
          title={`Remove ${tenant.name} for good?`}
          consequence="This erases the organisation and everything about it: its history, settings, users and knowledge documents."
          notes={[backupsNote]}
          nameLabel="Type the organisation's name to confirm"
          confirmLabel="Remove organisation"
          name={tenant.name}
          pending={remove.isPending}
          error={remove.error}
          onConfirm={(confirmName) => remove.mutate(confirmName)}
          onEdit={() => remove.reset()}
          onCloseAutoFocus={(event) => {
            // Removed: the page has moved on, and the shell has focused the new one.
            if (!trigger.current?.isConnected) return event.preventDefault();
            // Switched back on meanwhile: the button is off now, so land on the line that says why.
            if (trigger.current.disabled) {
              event.preventDefault();
              stillOnLine.current?.focus();
            }
          }}
        />
      }
    >
      <p className="max-w-[65ch] text-muted-foreground">
        Erase this organisation and everything about it: history, settings, users, knowledge documents. It can't be
        restored.
      </p>
      {on && (
        <p ref={stillOnLine} id={stillOnId} tabIndex={-1} className="font-medium focus-visible:outline-none">
          Switch the organisation off first.
        </p>
      )}
    </DangerRow>
  );
}
