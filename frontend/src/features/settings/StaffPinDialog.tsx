// A saved staff member's dial-out PIN: set, change or remove it. It acts at once, outside the settings form's Save,
// because the PIN is never part of the tenant: the server keeps only a hash and tells us who has one.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { KeyRoundIcon } from "lucide-react";
import { cn } from "cn";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { PinState } from "./StaffSection";
import { toast } from "sonner";
import { z } from "zod";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { tenantApi, tenantKeys } from "@/features/tenants/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { ApiError, errorMessage } from "@/lib/errors";

// The API also refuses easy ones (1111, 1234, 654321), in its own words, under the field.
const pinSchema = z.object({ pin: z.string().regex(/^[0-9]{4,6}$/, "Use 4 to 6 digits.") });
type PinValues = z.infer<typeof pinSchema>;

/**
 * The key button on a staff row: a strong key when a PIN is set, a faint one when not. It opens the PIN dialog for a
 * saved person; a new or renamed person must be saved first, so their key stays inert and says so.
 */
export function StaffPinButton({ tenantId, pin, id }: { tenantId: number; pin: PinState; id: string }) {
  const [open, setOpen] = useState(false);
  const statusId = `${id}-pin-status`;
  if (pin.kind === "none") return <span className="size-8" aria-hidden="true" />;
  if (pin.kind === "unsaved") {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            tabIndex={0}
            className="relative inline-flex size-8 items-center justify-center rounded-md text-muted-foreground/40 outline-none pointer-coarse:after:absolute pointer-coarse:after:-inset-2.5 focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <KeyRoundIcon className="size-4" aria-hidden="true" />
            <span className="sr-only">Dial-out PIN: </span>
            <span className="sr-only">Save first</span>
          </span>
        </TooltipTrigger>
        <TooltipContent>Save first, then set a dial-out PIN.</TooltipContent>
      </Tooltip>
    );
  }
  const { name, hasPin } = pin;
  const status = hasPin ? "PIN set" : "No PIN";
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Tooltip>
        <TooltipTrigger asChild>
          <DialogTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={cn("relative pointer-coarse:after:absolute pointer-coarse:after:-inset-1.5", hasPin ? "text-foreground" : "text-muted-foreground/50")}
              aria-label={`${hasPin ? "Change or remove" : "Set"} the dial-out PIN for ${name}`}
              aria-describedby={statusId}
            >
              <KeyRoundIcon aria-hidden="true" />
            </Button>
          </DialogTrigger>
        </TooltipTrigger>
        <TooltipContent>{hasPin ? "PIN set: change or remove it" : "No PIN: set one"}</TooltipContent>
      </Tooltip>
      <span id={statusId} className="sr-only">
        {status}
      </span>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-sm">
        {/* Mounted only while open, so every opening starts with an empty field. */}
        <PinForm tenantId={tenantId} name={name} hasPin={hasPin} onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function PinForm({ tenantId, name, hasPin, onDone }: { tenantId: number; name: string; hasPin: boolean; onDone: () => void }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<PinValues>({ resolver: zodResolver(pinSchema), mode: "onTouched", defaultValues: { pin: "" } });
  const error = form.formState.errors.pin?.message;

  // The tenant says who has a PIN; ask again so the row shows the change.
  const refresh = () => void queryClient.invalidateQueries({ queryKey: tenantKeys.detail(tenantId) });
  const onError = (err: unknown) => {
    if (err instanceof ApiError && Object.keys(err.fieldErrors).length) {
      // "name" has no field here (it means the list changed since it was loaded), so it shows above the form.
      setFormError(applyFieldErrors(form, err.fieldErrors, ["pin"]));
      return;
    }
    setFormError(errorMessage(err));
  };

  const save = useMutation({
    mutationFn: (pin: string) => tenantApi.setStaffPin(tenantId, name, pin),
    meta: { handlesErrors: true },
    onSuccess: () => {
      toast.success(hasPin ? `PIN changed for ${name}.` : `PIN set for ${name}.`);
      refresh();
      onDone();
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: () => tenantApi.removeStaffPin(tenantId, name),
    meta: { handlesErrors: true },
    onSuccess: () => {
      toast.success(`PIN removed for ${name}. They can't dial out until a new one is set.`);
      refresh();
      onDone();
    },
    onError,
  });
  const busy = save.isPending || remove.isPending;

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    save.mutate(values.pin);
  });

  return (
    <form
      onSubmit={(event) => {
        // React carries events up through the portal, into the settings form this dialog opens from: stop there, or
        // saving a PIN would also save (or check) the whole page.
        event.stopPropagation();
        void onSubmit(event);
      }}
      noValidate
      className="grid gap-4"
    >
      <DialogHeader>
        <DialogTitle>{`Dial-out PIN for ${name}`}</DialogTitle>
        <DialogDescription>
          They key it in on their phone, then press #, before Keevah dials an outside number for them. It can't be shown
          again, only changed. Renaming someone removes their PIN.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <Field data-invalid={!!error}>
        <FieldLabel htmlFor={`${id}-pin`}>{hasPin ? "New PIN" : "PIN"}</FieldLabel>
        <Input
          id={`${id}-pin`}
          type="password"
          inputMode="numeric"
          autoComplete="off"
          className="w-36 font-mono tracking-widest"
          aria-invalid={!!error}
          aria-describedby={[`${id}-pin-hint`, error && `${id}-pin-error`].filter(Boolean).join(" ")}
          {...form.register("pin")}
        />
        <FieldDescription id={`${id}-pin-hint`}>4 to 6 digits. Avoid 1111 or 1234.</FieldDescription>
        <FieldError id={`${id}-pin-error`}>{error}</FieldError>
      </Field>

      <DialogFooter className="sm:justify-between">
        {hasPin ? (
          <Button
            type="button"
            variant="outline"
            className="text-destructive hover:text-destructive"
            disabled={busy}
            onClick={() => {
              setFormError(null);
              remove.mutate();
            }}
          >
            {remove.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {remove.isPending ? "Removing…" : "Remove PIN"}
          </Button>
        ) : (
          <span aria-hidden="true" />
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row">
          <DialogClose asChild>
            <Button type="button" variant="outline">
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={busy}>
            {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {save.isPending ? "Saving…" : "Save PIN"}
          </Button>
        </div>
      </DialogFooter>
    </form>
  );
}
