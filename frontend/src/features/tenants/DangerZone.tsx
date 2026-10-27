// An organisation's Danger zone, at the foot of its edit view (super admins only; the API refuses everyone else):
// clear its history, or remove it for good. Each asks for the organisation's name first.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type ReactElement, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { FormError } from "@/components/common/states";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { backupsQuery } from "@/features/system/api";
import { LEAVE_WITHOUT_ASKING } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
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
    // A hairline card like the settings sections; the danger tone is only its 30% red hairline and the buttons.
    <Card
      id="danger-zone"
      role="region"
      aria-labelledby="danger-zone-heading"
      className="max-w-3xl scroll-mt-20 ring-destructive/30"
    >
      <CardHeader className="border-b">
        <CardTitle>
          <h2 id="danger-zone-heading">Danger zone</h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="divide-y p-0">
        <ClearHistory tenant={tenant} backupsNote={note} />
        <RemoveOrganisation tenant={tenant} backupsNote={note} />
      </CardContent>
    </Card>
  );
}

/** One action: what it does on the left, its button on the right (stacked on phones). */
function DangerRow({ title, children, action }: { title: string; children: ReactNode; action: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 px-(--card-spacing) py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
      <div className="min-w-0 space-y-1">
        <h3 className="font-semibold">{title}</h3>
        {children}
      </div>
      <div className="shrink-0">{action}</div>
    </div>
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
          consequence="Its calls, transcripts, messages, Couldn't answer questions, usage figures and test calls are erased for good; its settings, users and knowledge stay."
          notes={["On its setup checklist, “Test call completed” goes back to “To do”.", backupsNote]}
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
        Erase this organisation's calls, transcripts, messages, Couldn't answer questions, usage figures and test
        calls. Its settings, users and knowledge stay. This can't be undone.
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

interface ConfirmByNameProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The button that opens it; focus returns there when it closes. */
  trigger: ReactElement;
  title: string;
  /** What goes, in one sentence. The danger button is described by it too. */
  consequence: string;
  /** Anything else to know first, one sentence each. */
  notes: string[];
  confirmLabel: string;
  /** The saved name: what the API compares with (spaces around it don't count, case does). */
  name: string;
  pending: boolean;
  error: Error | null;
  onConfirm: (confirmName: string) => void;
  /** The name was edited after a refusal: the refusal no longer applies. */
  onEdit: () => void;
  onCloseAutoFocus?: (event: Event) => void;
}

/**
 * An alert dialog that starts on Cancel (Radix's default for one), so Enter never erases anything by accident. The
 * danger button waits for the organisation's exact name. While the request is out it can't be closed or sent again.
 */
function ConfirmByName({
  open,
  onOpenChange,
  trigger,
  title,
  consequence,
  notes,
  confirmLabel,
  name,
  pending,
  error,
  onConfirm,
  onEdit,
  onCloseAutoFocus,
}: ConfirmByNameProps) {
  const consequenceId = useId();
  return (
    <AlertDialog open={open} onOpenChange={(next) => (pending ? undefined : onOpenChange(next))}>
      <AlertDialogTrigger asChild>{trigger}</AlertDialogTrigger>
      <AlertDialogContent
        className="data-[size=default]:sm:max-w-md"
        onEscapeKeyDown={(event) => {
          if (pending) event.preventDefault();
        }}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <AlertDialogHeader>
          {/* A long organisation name with no spaces wraps rather than widening the dialog past a phone. */}
          <AlertDialogTitle className="wrap-anywhere">{title}</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="space-y-2">
              <p id={consequenceId}>{consequence}</p>
              {notes.map((note) => (
                <p key={note}>{note}</p>
              ))}
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        {/* Mounted only while open, so every open starts empty. */}
        <NameForm
          name={name}
          confirmLabel={confirmLabel}
          consequenceId={consequenceId}
          pending={pending}
          error={error}
          onConfirm={onConfirm}
          onEdit={onEdit}
        />
      </AlertDialogContent>
    </AlertDialog>
  );
}

function NameForm({
  name,
  confirmLabel,
  consequenceId,
  pending,
  error,
  onConfirm,
  onEdit,
}: Pick<ConfirmByNameProps, "name" | "confirmLabel" | "pending" | "error" | "onConfirm" | "onEdit"> & {
  consequenceId: string;
}) {
  const [typed, setTyped] = useState("");
  const fieldId = useId();
  const errorId = `${fieldId}-error`;
  const field = useRef<HTMLInputElement>(null);
  const matches = typed.trim() === name.trim();
  // A 422 is about the name (it may have been renamed since this page loaded): under the field. Anything else (the
  // organisation was switched back on, too many tries, no connection) goes above the buttons.
  const wrongName =
    error instanceof ApiError && error.status === 422 ? (error.fieldErrors.confirm_name ?? error.message) : null;
  const problem = error && !wrongName ? errorMessage(error) : null;

  useEffect(() => {
    if (wrongName) field.current?.focus();
  }, [wrongName]);

  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (matches && !pending) onConfirm(typed.trim());
      }}
    >
      <Field data-invalid={!!wrongName}>
        <FieldLabel htmlFor={fieldId}>Type the organisation's name to confirm</FieldLabel>
        <Input
          ref={field}
          id={fieldId}
          value={typed}
          onChange={(event) => {
            setTyped(event.target.value);
            if (error) onEdit();
          }}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          aria-invalid={!!wrongName}
          aria-describedby={wrongName ? errorId : undefined}
        />
        <FieldError id={errorId}>{wrongName}</FieldError>
      </Field>
      <FormError message={problem} />
      <AlertDialogFooter>
        <AlertDialogCancel disabled={pending}>Cancel</AlertDialogCancel>
        <Button type="submit" variant="destructive" disabled={!matches || pending} aria-describedby={consequenceId}>
          {pending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {confirmLabel}
        </Button>
      </AlertDialogFooter>
    </form>
  );
}
