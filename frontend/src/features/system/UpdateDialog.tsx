// Update now and Schedule: Back up first, the password, and for a schedule the date and time. Opened from System
// health → Updates, from the release notes there, and from the dashboard's update notice.
//
// Back up first (#31) is ticked by default. With backups set up, a full backup goes to the backup location (named,
// never its credentials, with its free space), kept and labelled "Before update to X", with an optional copy to
// download. Without them: download a one-off backup, then update (Update now only); set up backups first; or update
// without a backup. Going without a backup always needs the "I understand" box ticked, and is audited.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Controller, useForm, useWatch, type Control, type FieldErrors, type UseFormRegister } from "react-hook-form";
import { Link } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { CurrentPasswordField } from "@/components/common/PasswordInput";
import { FormError } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useReturnFocus } from "@/hooks/use-return-focus";
import { ApiError, errorMessage } from "@/lib/errors";
import { formatSize } from "@/lib/format";
import { updateBackupPlanQuery, updatesApi, type UpdateBackupPlan, type UpdateRequest, type UpdatesView } from "./api";
import { Choices } from "./BackUpNow";
import { agoText, formatLocal, localInputToUtc, tomorrowAtTwo } from "./updates";

export type UpdateMode = "now" | "schedule";

/** "setup" isn't sent: it shows the way to Settings → Backups instead of the submit button. */
type BackupChoice = "location" | "download" | "setup" | "none";

const baseSchema = z.object({
  current_password: z.string().min(1, "Enter your password."),
  at: z.string(),
  choice: z.enum(["location", "download", "setup", "none"]),
  also_download: z.boolean(),
  age_recipient: z.string(),
  confirm_no_backup: z.boolean(),
});
type DialogValues = z.infer<typeof baseSchema>;
const FIELDS = ["current_password", "at", "age_recipient", "confirm_no_backup", "also_download"] as const;
const SETUP_HREF = "/settings/backups?then=update";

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
      <DialogContent {...returnFocus} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {mode && <UpdateLoader view={view} mode={mode} onDone={onDone} />}
      </DialogContent>
    </Dialog>
  );
}

/** Asks what Back up first would do, then shows the form (its defaults depend on it). */
function UpdateLoader({ view, mode, onDone }: { view: UpdatesView; mode: UpdateMode; onDone: (next: UpdatesView) => void }) {
  const plan = useQuery(updateBackupPlanQuery());
  if (plan.isPending) {
    return (
      <div className="grid gap-4" aria-busy="true">
        <DialogHeader>
          <DialogTitle>{mode === "schedule" ? `Schedule the update to Keevah ${view.latest}` : `Update to Keevah ${view.latest} now?`}</DialogTitle>
          <DialogDescription>Checking backups…</DialogDescription>
        </DialogHeader>
        <Skeleton className="h-24" aria-hidden="true" />
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline">
              Cancel
            </Button>
          </DialogClose>
        </DialogFooter>
      </div>
    );
  }
  // Couldn't ask: go by what the page knows, without the location's name or free space.
  const known: UpdateBackupPlan = plan.data ?? {
    configured: view.backups,
    location: null,
    free_bytes: null,
    needed_bytes: null,
    enough: true,
    warning: null,
    last_backup_at: null,
    has_key: false,
    kept: 0,
    kept_max: 10,
  };
  return <UpdateForm view={view} mode={mode} plan={known} onDone={onDone} />;
}

function UpdateForm({
  view,
  mode,
  plan,
  onDone,
}: {
  view: UpdatesView;
  mode: UpdateMode;
  plan: UpdateBackupPlan;
  onDone: (next: UpdatesView) => void;
}) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const schedule = mode === "schedule";
  const latest = view.latest!;
  const schema = baseSchema.superRefine((v, ctx) => {
    if (schedule && localInputToUtc(v.at) === null) ctx.addIssue({ code: "custom", path: ["at"], message: "Choose a date and time." });
    if (v.choice === "none" && !v.confirm_no_backup) {
      ctx.addIssue({ code: "custom", path: ["confirm_no_backup"], message: "Tick this to update without a backup." });
    }
    if (v.choice === "download" && !plan.has_key && !v.age_recipient.trim().startsWith("age1")) {
      ctx.addIssue({ code: "custom", path: ["age_recipient"], message: "Paste the public key; it starts with age1." });
    }
  });
  const form = useForm<DialogValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      current_password: "",
      at: schedule ? tomorrowAtTwo() : "",
      choice: plan.configured ? "location" : schedule ? "setup" : "download",
      also_download: false,
      age_recipient: "",
      confirm_no_backup: false,
    },
  });
  const { errors } = form.formState;
  const choice = useWatch({ control: form.control, name: "choice" }) as BackupChoice;

  const save = useMutation({
    mutationFn: (values: DialogValues) => updatesApi.update(requestOf(values, schedule, plan)),
    meta: { handlesErrors: true },
    onSuccess: (next, values) => {
      onDone(next);
      toast.success(
        schedule && next.scheduled
          ? `Keevah ${latest} will be installed on ${formatLocal(next.scheduled.at)}.`
          : values.choice === "download" || values.also_download
            ? "Backing up first. Download the backup when it's ready; the update carries on once you have."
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
        <li>If the install fails, the version you have now is put back.</li>
      </ul>

      <BackUpFirst id={id} control={form.control} plan={plan} schedule={schedule} latest={latest} choice={choice} errors={errors} register={form.register} />

      <FormError message={formError} />

      {choice !== "setup" && (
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
      )}

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        {choice === "setup" ? (
          <Button asChild>
            <Link to={SETUP_HREF}>Set up backups</Link>
          </Button>
        ) : (
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {schedule ? "Schedule update" : choice === "download" ? "Back up, then update" : "Update now"}
          </Button>
        )}
      </DialogFooter>
    </form>
  );
}

function requestOf(values: DialogValues, schedule: boolean, plan: UpdateBackupPlan): UpdateRequest {
  const body: UpdateRequest = { current_password: values.current_password };
  if (schedule) body.at = localInputToUtc(values.at)!;
  if (values.choice === "location") {
    body.backup = "location";
    if (!schedule && values.also_download) body.also_download = true;
  } else if (values.choice === "download") {
    body.backup = "download";
    if (!plan.has_key) body.age_recipient = values.age_recipient.trim();
  } else {
    body.backup = "none";
    body.confirm_no_backup = values.confirm_no_backup;
  }
  return body;
}

type FormBits = {
  id: string;
  control: Control<DialogValues>;
  plan: UpdateBackupPlan;
  schedule: boolean;
  latest: string;
  choice: BackupChoice;
  errors: FieldErrors<DialogValues>;
  register: UseFormRegister<DialogValues>;
};

/** The Back up first section: a tick box when backups are set up, otherwise the three ways on. */
function BackUpFirst(bits: FormBits) {
  const { id, plan, schedule, latest, choice, control } = bits;
  const last = agoText(plan.last_backup_at);
  return (
    <section aria-labelledby={`${id}-backup-title`} className="space-y-3 rounded-lg border p-4">
      <h3 id={`${id}-backup-title`} className="text-sm font-semibold">
        Back up first
      </h3>
      {plan.configured ? (
        <>
          <Controller
            control={control}
            name="choice"
            render={({ field }) => (
              <label className="flex cursor-pointer items-start gap-3 text-sm select-none">
                <Checkbox
                  id={`${id}-backup`}
                  className="mt-0.5"
                  checked={field.value === "location"}
                  onCheckedChange={(checked) => field.onChange(checked ? "location" : "none")}
                  aria-describedby={`${id}-backup-hint`}
                />
                <span>
                  <span className="block font-medium">Back up first</span>
                  <span id={`${id}-backup-hint`} className="block text-muted-foreground">
                    A full backup is saved to {plan.location ?? "the backup location"}
                    {plan.free_bytes !== null ? ` (${formatSize(plan.free_bytes)} free)` : ""} before updating. It&apos;s kept
                    out of automatic clean-up and labelled &ldquo;Before update to {latest}&rdquo;. If it fails, nothing is changed.
                  </span>
                </span>
              </label>
            )}
          />
          {choice === "location" && plan.warning && <p className={plan.enough ? "text-sm text-muted-foreground" : "text-sm text-destructive"}>{plan.warning}</p>}
          {choice === "location" && plan.kept >= plan.kept_max && (
            <p className="text-sm text-muted-foreground">
              {plan.kept_max} backups are kept already, so this one can&apos;t be kept: automatic clean-up removes it in time.
            </p>
          )}
          {choice === "location" && !schedule && (
            <Controller
              control={control}
              name="also_download"
              render={({ field }) => (
                <label className="flex cursor-pointer items-start gap-3 pl-7 text-sm select-none">
                  <Checkbox id={`${id}-also`} className="mt-0.5" checked={field.value} onCheckedChange={(c) => field.onChange(!!c)} aria-describedby={`${id}-also-hint`} />
                  <span>
                    <span className="block font-medium">Also download a copy to this computer</span>
                    <span id={`${id}-also-hint`} className="block text-muted-foreground">
                      The update waits until you&apos;ve downloaded it.
                    </span>
                  </span>
                </label>
              )}
            />
          )}
          {choice === "none" && <NoBackupConfirm {...bits} />}
        </>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            Backups aren&apos;t set up, so nothing is saved automatically before the update.
            {schedule && " If they're set up before the update runs, a backup is taken first."}
          </p>
          <Controller
            control={control}
            name="choice"
            render={({ field }) => (
              <Choices<BackupChoice>
                legend="Before updating"
                name={`${id}-way`}
                value={field.value as BackupChoice}
                onChange={field.onChange}
                choices={[
                  ...(schedule
                    ? []
                    : [
                        {
                          value: "download" as const,
                          label: "Download a backup to this computer, then update",
                          hint: "An encrypted one-off backup. The update starts once you've downloaded it.",
                        },
                      ]),
                  { value: "setup", label: "Set up backups", hint: "Opens Settings → Backups. Come back to the update once they're set up." },
                  { value: "none", label: "Update without a backup" },
                ]}
              />
            )}
          />
          {choice === "download" && !plan.has_key && <KeyField {...bits} />}
          {choice === "download" && plan.warning && <p className={plan.enough ? "text-sm text-muted-foreground" : "text-sm text-destructive"}>{plan.warning}</p>}
          {choice === "none" && <NoBackupConfirm {...bits} />}
        </>
      )}
      <p className="text-sm text-muted-foreground">
        {last ? `Last backup: ${last}.` : "No full backup has been taken yet."}
      </p>
    </section>
  );
}

function KeyField({ id, errors, register }: FormBits) {
  return (
    <Field data-invalid={!!errors.age_recipient}>
      <FieldLabel htmlFor={`${id}-key`}>Public key to encrypt it to</FieldLabel>
      <Input
        id={`${id}-key`}
        placeholder="age1…"
        spellCheck={false}
        autoComplete="off"
        className="font-mono text-sm"
        aria-invalid={!!errors.age_recipient}
        aria-describedby={`${id}-key-hint${errors.age_recipient ? ` ${id}-key-error` : ""}`}
        {...register("age_recipient")}
      />
      <FieldDescription id={`${id}-key-hint`}>
        An age public key. Only its private key can open the backup, so keep that safe and off the server. Make a pair
        with age-keygen.
      </FieldDescription>
      <FieldError id={`${id}-key-error`}>{errors.age_recipient?.message}</FieldError>
    </Field>
  );
}

function NoBackupConfirm({ id, control, errors }: FormBits) {
  return (
    <Alert variant="destructive">
      <AlertDescription className="space-y-2">
        <p>Without a backup there&apos;s no way back if the new version causes problems.</p>
        <Controller
          control={control}
          name="confirm_no_backup"
          render={({ field }) => (
            <label className="flex cursor-pointer items-start gap-3 text-sm font-medium text-foreground select-none">
              <Checkbox
                id={`${id}-confirm`}
                className="mt-0.5"
                checked={field.value}
                onCheckedChange={(c) => field.onChange(!!c)}
                aria-invalid={!!errors.confirm_no_backup}
                aria-describedby={errors.confirm_no_backup ? `${id}-confirm-error` : undefined}
              />
              I understand I can&apos;t roll back without a backup
            </label>
          )}
        />
        <FieldError id={`${id}-confirm-error`}>{errors.confirm_no_backup?.message}</FieldError>
      </AlertDescription>
    </Alert>
  );
}
