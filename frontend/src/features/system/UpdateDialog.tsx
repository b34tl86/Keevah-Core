// Update now and Schedule: the password, and for a schedule the date and time. Opened from System health → Updates,
// from the release notes there, and from the dashboard's update notice.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { CurrentPasswordField } from "@/components/common/PasswordInput";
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
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useReturnFocus } from "@/hooks/use-return-focus";
import { ApiError, errorMessage } from "@/lib/errors";
import { updatesApi, type UpdatesView } from "./api";
import { formatLocal, localInputToUtc, tomorrowAtTwo } from "./updates";

export type UpdateMode = "now" | "schedule";

const nowSchema = z.object({ current_password: z.string().min(1, "Enter your password."), at: z.string() });
type DialogValues = z.infer<typeof nowSchema>;
const FIELDS = ["current_password", "at"] as const;

export function UpdateDialog({
  view,
  mode,
  onOpenChange,
  onDone,
}: {
  view: UpdatesView;
  mode: UpdateMode | null;
  onOpenChange: (open: boolean) => void;
  onDone: (next: UpdatesView) => void;
}) {
  const returnFocus = useReturnFocus();
  return (
    <Dialog open={mode !== null} onOpenChange={onOpenChange}>
      <DialogContent {...returnFocus} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        {mode && <UpdateForm key={mode} view={view} mode={mode} onDone={onDone} />}
      </DialogContent>
    </Dialog>
  );
}

function UpdateForm({ view, mode, onDone }: { view: UpdatesView; mode: UpdateMode; onDone: (next: UpdatesView) => void }) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const schedule = mode === "schedule";
  const schema = schedule
    ? nowSchema.refine((v) => localInputToUtc(v.at) !== null, { path: ["at"], message: "Choose a date and time." })
    : nowSchema;
  const form = useForm<DialogValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { current_password: "", at: schedule ? tomorrowAtTwo() : "" },
  });
  const { errors } = form.formState;
  const latest = view.latest!;

  const save = useMutation({
    mutationFn: (values: DialogValues) =>
      updatesApi.update(schedule ? { current_password: values.current_password, at: localInputToUtc(values.at)! } : { current_password: values.current_password }),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      onDone(next);
      toast.success(
        schedule && next.scheduled
          ? `Keevah ${latest} will be installed on ${formatLocal(next.scheduled.at)}.`
          : `Updating to Keevah ${latest}. The dashboard restarts in a minute or two.`,
      );
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELDS));
      } else {
        setFormError(errorMessage(error));
      }
    },
  });

  const calls = view.live_calls;
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={form.handleSubmit((values) => {
        setFormError(null);
        save.mutate(values);
      })}
    >
      <DialogHeader>
        <DialogTitle>{schedule ? `Schedule the update to Keevah ${latest}` : `Update to Keevah ${latest} now?`}</DialogTitle>
        <DialogDescription>
          Keevah {latest} replaces {view.installed}. The dashboard is unavailable for a minute or two while Keevah
          restarts.
        </DialogDescription>
      </DialogHeader>

      <ul className="list-disc space-y-1 pl-5 text-sm">
        {schedule ? (
          <li>Calls in progress at that time get 20 seconds to finish, then go to the fallback extension. Choose a quiet hour.</li>
        ) : calls > 0 ? (
          <li className="font-medium">
            {calls === 1 ? "1 call is" : `${calls} calls are`} in progress. {calls === 1 ? "It gets" : "They get"} 20 seconds to
            finish, then {calls === 1 ? "goes" : "go"} to the fallback extension.
          </li>
        ) : (
          <li>No calls are in progress. Calls that start during the update go to the fallback extension.</li>
        )}
        <li>
          {view.backups
            ? "A backup is taken first. If it fails, nothing is changed."
            : "Backups aren't set up, so no backup is taken first."}
        </li>
        <li>If the install fails, the version you have now is put back.</li>
      </ul>

      <FormError message={formError} />

      <FieldGroup>
        {schedule && (
          <Field data-invalid={!!errors.at}>
            <FieldLabel htmlFor={`${id}-at`}>When</FieldLabel>
            <Input
              id={`${id}-at`}
              type="datetime-local"
              aria-invalid={!!errors.at}
              aria-describedby={`${id}-at-hint${errors.at ? ` ${id}-at-error` : ""}`}
              {...form.register("at")}
            />
            <FieldDescription id={`${id}-at-hint`}>
              Your time ({Intl.DateTimeFormat().resolvedOptions().timeZone.replaceAll("_", " ")}), within the next 30 days.
            </FieldDescription>
            <FieldError id={`${id}-at-error`}>{errors.at?.message}</FieldError>
          </Field>
        )}
        <CurrentPasswordField id={`${id}-password`} error={errors.current_password?.message} {...form.register("current_password")} />
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {schedule ? "Schedule update" : "Update now"}
        </Button>
      </DialogFooter>
    </form>
  );
}
