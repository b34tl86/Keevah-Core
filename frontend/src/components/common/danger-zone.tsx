// The pattern for actions that erase for good: a Danger zone card with a row per action, and the alert dialog that asks
// for the name before it goes ahead. See DESIGN.md, "Danger zone".
import { useEffect, useId, useRef, useState, type ReactElement, type ReactNode } from "react";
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
import { ApiError, errorMessage } from "@/lib/errors";

/** The card: a hairline card with a 30% red hairline, titled "Danger zone", its rows divided by hairlines. */
export function DangerZoneCard({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <Card id={id} role="region" aria-labelledby="danger-zone-heading" className="scroll-mt-20 ring-destructive/30">
      <CardHeader>
        <CardTitle>
          <h2 id="danger-zone-heading">Danger zone</h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="divide-y p-0">{children}</CardContent>
    </Card>
  );
}

/** One action: what it does on the left, its button on the right (stacked on phones). */
export function DangerRow({ title, children, action }: { title: string; children: ReactNode; action: ReactNode }) {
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

export interface ConfirmByNameProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The button that opens it; focus returns there when it closes. */
  trigger: ReactElement;
  title: string;
  /** What goes, in one sentence. The danger button is described by it too. */
  consequence: string;
  /** Anything else to know first, one sentence each. */
  notes: string[];
  /** The label over the name field, e.g. "Type the organisation's name to confirm". */
  nameLabel: string;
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
export function ConfirmByName({
  open,
  onOpenChange,
  trigger,
  title,
  consequence,
  notes,
  nameLabel,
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
          nameLabel={nameLabel}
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
  nameLabel,
  confirmLabel,
  consequenceId,
  pending,
  error,
  onConfirm,
  onEdit,
}: Pick<ConfirmByNameProps, "name" | "nameLabel" | "confirmLabel" | "pending" | "error" | "onConfirm" | "onEdit"> & {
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
        <FieldLabel htmlFor={fieldId}>{nameLabel}</FieldLabel>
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
