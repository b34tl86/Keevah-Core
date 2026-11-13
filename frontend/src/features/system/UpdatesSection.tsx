// System health → Updates: what's installed, the newest release and what's in it, and installing it now or at a
// chosen time. While an update runs the page asks every few seconds. Keevah restarts partway through, so for a minute
// or two the requests fail; that's expected, and the page says it's restarting rather than showing an error.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClockIcon, DownloadIcon, RefreshCwIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { StateWord } from "@/components/common/badges";
import { PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { updatesApi, updatesKey, updatesQuery, type UpdatesView } from "./api";
import { DownloadLink } from "./BackUpNow";
import { ReleaseNotesDialog, WhatsNew } from "./ReleaseNotes";
import { UpdateDialog, type UpdateMode } from "./UpdateDialog";
import { formatLocal, isRollback, underWay } from "./updates";
import { InfoTip } from "@/components/common/InfoTip";

const FOLLOW_EVERY_MS = 3_000;

/** How to make a GitHub token with the least it needs. */
const TOKEN_STEPS =
  "Make a token on GitHub under Settings → Developer settings → Personal access tokens → Fine-grained tokens, with access to only Keevah-Core and Contents: Read-only.";

export function UpdatesSection() {
  const queryClient = useQueryClient();
  const updates = useQuery({
    ...updatesQuery(),
    refetchInterval: (query) => (underWay(query.state.data) ? FOLLOW_EVERY_MS : false),
  });
  const [dialog, setDialog] = useState<UpdateMode | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const view = updates.data;

  const check = useMutation({
    mutationFn: updatesApi.check,
    meta: { handlesErrors: true },
    onSuccess: (next) => queryClient.setQueryData(updatesKey, next),
    onError: (error) => toast.error(isStatus(error, 429) ? "Checked a moment ago. Try again in a minute." : errorMessage(error)),
  });
  const cancel = useMutation({
    mutationFn: updatesApi.cancelScheduled,
    meta: { handlesErrors: true },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: updatesKey });
      toast.success("The scheduled update was cancelled.");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const busy = underWay(view);
  const checkButton = view?.available ? (
    <Button variant="outline" size="sm" disabled={check.isPending || busy} onClick={() => check.mutate()}>
      {check.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : <RefreshCwIcon data-icon="inline-start" aria-hidden="true" />}
      Check now
    </Button>
  ) : undefined;

  return (
    <Section
      id="updates"
      title="Updates"
      info="New releases of Keevah, and what's in them. Install the newest now, or at a time you choose."
      action={checkButton}
    >
      {updates.isPending ? (
        <Skeleton className="h-16" aria-hidden="true" />
      ) : !view ? (
        <ErrorState error={updates.error} title="Couldn't load updates" onRetry={() => void updates.refetch()} />
      ) : !view.available ? (
        <p className="text-sm text-muted-foreground">
          Installed: Keevah {view.installed}. This installation is updated by hand. Updating from here works on servers
          set up with the installer (scripts/install.sh).
        </p>
      ) : (
        <div className="space-y-5">
          {busy ? (
            <UpdateProgress view={view} restarting={updates.isError} />
          ) : (
            <>
              <LastOutcome view={view} />
              <Available
                view={view}
                onUpdateNow={() => setDialog("now")}
                onSchedule={() => setDialog("schedule")}
                onCancel={() => cancel.mutate()}
                cancelling={cancel.isPending}
                onNotes={() => setNotesOpen(true)}
              />
              <GitHubAccess view={view} />
            </>
          )}
        </div>
      )}
      {view?.latest && (
        <ReleaseNotesDialog
          view={view}
          open={notesOpen && !busy}
          onOpenChange={setNotesOpen}
          onUpdateNow={() => setDialog("now")}
          onSchedule={() => setDialog("schedule")}
        />
      )}
      {view?.latest && (
        <UpdateDialog
          view={view}
          mode={dialog}
          onOpenChange={(open) => !open && setDialog(null)}
          onDone={(next) => {
            queryClient.setQueryData(updatesKey, next);
            setDialog(null);
            setNotesOpen(false);
          }}
        />
      )}
    </Section>
  );
}

function Available({
  view,
  onUpdateNow,
  onSchedule,
  onCancel,
  cancelling,
  onNotes,
}: {
  view: UpdatesView;
  onUpdateNow: () => void;
  onSchedule: () => void;
  onCancel: () => void;
  cancelling: boolean;
  onNotes: () => void;
}) {
  const { check, latest, scheduled } = view;
  const checked = check?.ok ? `Last checked ${formatLocal(check.at)}.` : null;
  return (
    <div className="space-y-4">
      <dl className="grid gap-x-6 gap-y-3 text-sm @md:grid-cols-2">
        <div>
          <dt className="text-muted-foreground">Installed</dt>
          <dd className="font-medium tabular-nums">Keevah {view.installed}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Newest release</dt>
          <dd className="font-medium tabular-nums">
            {latest ? (
              <span className="inline-flex items-center gap-2">
                Keevah {latest} <StateWord tone="progress">New</StateWord>
              </span>
            ) : check ? (
              "Keevah is up to date"
            ) : (
              "Not checked yet"
            )}
          </dd>
        </div>
      </dl>

      {check && !check.ok && (
        <Alert>
          <AlertTitle>Couldn&apos;t check for updates</AlertTitle>
          <AlertDescription>
            {check.error}
            {check.last_ok_at && ` The last check that worked was ${formatLocal(check.last_ok_at)}.`}
          </AlertDescription>
        </Alert>
      )}
      {!latest && checked && <p className="text-sm text-muted-foreground">{checked}</p>}

      {latest && (
        <>
          {scheduled ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border bg-muted/40 px-4 py-3 text-sm">
              <CalendarClockIcon aria-hidden="true" className="size-4 text-muted-foreground" />
              <p className="min-w-0 flex-1">
                Keevah {scheduled.version} will be installed on <strong className="font-medium">{formatLocal(scheduled.at)}</strong>
                {scheduled.by && <span className="text-muted-foreground">, scheduled by {scheduled.by}</span>}.{" "}
                <ScheduledBackup view={view} />
              </p>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={onSchedule}>
                  Change
                </Button>
                <Button variant="outline" size="sm" disabled={cancelling} onClick={onCancel}>
                  Cancel update
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Button onClick={onUpdateNow}>
                <DownloadIcon data-icon="inline-start" aria-hidden="true" />
                Update now
              </Button>
              <Button variant="outline" onClick={onSchedule}>
                <CalendarClockIcon data-icon="inline-start" aria-hidden="true" />
                Schedule
              </Button>
            </div>
          )}
          <WhatsNew notes={view.notes} onOpen={onNotes} />
        </>
      )}
    </div>
  );
}

/** What a scheduled update does about a backup. */
function ScheduledBackup({ view }: { view: UpdatesView }) {
  const choice = view.scheduled?.backup;
  if (!choice || choice.mode === "location" || (choice.if_set_up && view.backups)) {
    return <span className="text-muted-foreground">A backup is taken first.</span>;
  }
  if (choice.if_set_up) {
    return (
      <span className="font-medium text-destructive">
        Backups aren&apos;t set up, so no backup will be taken first.{" "}
        <Link to="/settings/backups?then=update" className="underline underline-offset-4">
          Set them up
        </Link>{" "}
        before then and one is.
      </span>
    );
  }
  return <span className="font-medium text-destructive">No backup will be taken first.</span>;
}

const tokenSchema = z.object({
  token: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9_]{20,255}$/, "That doesn't look like a GitHub token: letters, digits and _, with no spaces."),
});
type TokenValues = z.infer<typeof tokenSchema>;

/** For a private repository. The token is never shown again, only its last four characters. */
function GitHubAccess({ view }: { view: UpdatesView }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<TokenValues>({ resolver: zodResolver(tokenSchema), defaultValues: { token: "" } });
  const { errors, isDirty } = form.formState;
  const saved = view.github_token;
  const tokenLabel = saved.configured ? "New token" : "Token";

  const save = useMutation({
    mutationFn: (values: TokenValues) => updatesApi.saveToken(values.token),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(updatesKey, next);
      form.reset({ token: "" });
      toast.success("GitHub token saved. Releases are checked with it.");
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, ["token"]) : errorMessage(error));
    },
  });
  const remove = useMutation({
    mutationFn: updatesApi.removeToken,
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(updatesKey, next);
      toast.success("GitHub token removed.");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <form
      id="github-access"
      noValidate
      aria-labelledby={`${id}-title`}
      className="space-y-3 border-t pt-4"
      onSubmit={form.handleSubmit((values) => {
        setFormError(null);
        save.mutate(values);
      })}
    >
      <div className="space-y-1">
        <div className="flex items-center gap-1">
          <h3 id={`${id}-title`} className="text-sm font-semibold">
            GitHub access
          </h3>
          {/* How to make a token is what you need while there's none; once one is saved it waits behind the "?". */}
          {saved.configured && <InfoTip label="GitHub access">{TOKEN_STEPS}</InfoTip>}
        </div>
        <p className="text-sm text-muted-foreground">
          Needed while the repository is private.{!saved.configured && <> {TOKEN_STEPS}</>}
        </p>
      </div>
      <p className="text-sm" role="status">
        {saved.configured ? (
          <>
            In use: the token ending <span className="font-mono">{saved.last4}</span>, saved encrypted.
          </>
        ) : (
          "No token. Releases are checked without one, which works only while the repository is public."
        )}
      </p>
      <FormError message={formError} />
      <Field data-invalid={!!errors.token}>
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor={`${id}-token`}>{tokenLabel}</FieldLabel>
          <InfoTip label={tokenLabel} id={`${id}-token-hint`}>
            Tried with GitHub first: a token GitHub turns away isn&apos;t saved.
          </InfoTip>
        </div>
        <div className="max-w-md">
          <PasswordInput
            id={`${id}-token`}
            autoComplete="off"
            spellCheck={false}
            className="font-mono"
            aria-invalid={!!errors.token}
            aria-describedby={`${id}-token-hint${errors.token ? ` ${id}-token-error` : ""}`}
            {...form.register("token")}
          />
        </div>
        <FieldError id={`${id}-token-error`}>{errors.token?.message}</FieldError>
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Checking with GitHub…" : "Save token"}
        </Button>
        {saved.configured && (
          <Button type="button" variant="outline" disabled={remove.isPending} onClick={() => remove.mutate()}>
            Remove token
          </Button>
        )}
      </div>
    </form>
  );
}

const STEPS = [
  { key: "backing_up", label: "Backing up first" },
  { key: "download", label: "Downloading the backup" },
  { key: "fetching", label: "Getting the release" },
  { key: "installing", label: "Installing and restarting" },
  { key: "health", label: "Checking Keevah is healthy" },
] as const;

const ROLLBACK_STEPS = [
  { key: "checking", label: "Checking the version was installed here before" },
  { key: "installing", label: "Installing it and restarting" },
  { key: "restoring", label: "Restoring the backup taken before the update" },
  { key: "health", label: "Checking Keevah is healthy" },
] as const;


/** Whether this update backs up first, and whether it waits for a download. */
function backupSteps(view: UpdatesView, version: string | null | undefined) {
  const choice = view.preparing?.backup;
  const taken = view.backup_for && view.backup_for.version === version ? view.backup_for : null;
  if (!choice) return { backsUp: view.preparing ? view.backups : !!taken, download: !!taken?.download };
  return {
    backsUp: choice.mode !== "none" || (choice.if_set_up && view.backups),
    download: choice.mode === "download" || choice.also_download,
  };
}

/** An update or a rollback under way: its steps, where it is, and the log. Also on Settings → Version. */
export function UpdateProgress({ view, restarting }: { view: UpdatesView; restarting: boolean }) {
  const { preparing, run } = view;
  const live = run && !run.outcome ? run : null;
  const version = live?.to ?? preparing?.version ?? run?.to;
  const back = isRollback(view);
  const current =
    live?.step === "rolling_back"
      ? "rolling_back"
      : (live?.step ?? (preparing?.step === "backing_up" || preparing?.step === "download" ? preparing.step : back ? "checking" : "fetching"));
  const all: ReadonlyArray<{ key: string; label: string }> = back ? ROLLBACK_STEPS : STEPS;
  const order = all.map((step) => step.key);
  const { backsUp, download } = backupSteps(view, version);
  const steps = back
    ? all.filter((step) => step.key !== "restoring" || current === "restoring")
    : all.filter((step) => (step.key !== "backing_up" || backsUp) && (step.key !== "download" || download));
  const waiting = preparing?.step === "download" && !live;
  const status = restarting
    ? "Keevah is restarting. This page carries on once it's back."
    : current === "rolling_back"
      ? back
        ? `Keevah ${version} didn't come up healthy. Putting the version you had back.`
        : "The new version didn't install or start properly. Putting the previous version back."
      : current === "backing_up"
        ? `Backing up first, before updating to Keevah ${version}. Nothing changes until the backup is done.`
        : back
          ? `Rolling back to Keevah ${version}. The dashboard is unavailable for a few minutes while Keevah restarts; calls go to the fallback extension meanwhile.`
          : `Updating to Keevah ${version}. The dashboard is unavailable for a minute or two while Keevah restarts.`;
  return (
    <div className="space-y-4">
      {waiting ? (
        <DownloadStep view={view} />
      ) : (
        <p role="status" className="flex items-center gap-2 text-sm font-medium">
          <Spinner aria-hidden="true" />
          {status}
        </p>
      )}
      <ol className="space-y-1.5 text-sm" aria-label={back ? "Rollback steps" : "Update steps"}>
        {steps.map((step) => {
          const index = order.indexOf(step.key);
          const at = current === "rolling_back" ? order.length : order.indexOf(current);
          const state = index < at ? "done" : index === at ? "now" : "next";
          return (
            <li key={step.key} className={state === "next" ? "text-muted-foreground" : undefined} aria-current={state === "now" ? "step" : undefined}>
              {state === "done" ? "✓ " : state === "now" ? "→ " : "· "}
              {step.label}
            </li>
          );
        })}
      </ol>
      <Log lines={view.log} />
    </div>
  );
}

/** The backup is ready: download it, then the update carries on (or cancel it; the backup stays). */
function DownloadStep({ view }: { view: UpdatesView }) {
  const queryClient = useQueryClient();
  const taken = view.backup_for;
  const go = useMutation({
    mutationFn: updatesApi.continueAfterDownload,
    meta: { handlesErrors: true },
    onSuccess: (next) => queryClient.setQueryData(updatesKey, next),
    onError: (error) => toast.error(errorMessage(error)),
  });
  const stop = useMutation({
    mutationFn: updatesApi.cancelPreparing,
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(updatesKey, next);
      toast.success("The update was cancelled. Nothing was changed.");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <div className="space-y-3 rounded-lg border bg-muted/40 p-4 text-sm">
      <p role="status" className="font-medium">
        The backup is ready. Download it, then carry on with the update to Keevah {view.preparing?.version}.
      </p>
      <p className="text-muted-foreground">
        {taken?.where ? `It's also saved to ${taken.where}. ` : ""}It waits here for an hour; after that the update is
        stopped and nothing is changed.
      </p>
      {taken?.download && <DownloadLink name={taken.download.name} sha256={taken.download.sha256} size={taken.download.size_bytes} compact />}
      <div className="flex flex-wrap gap-2">
        <Button disabled={go.isPending} onClick={() => go.mutate()}>
          {go.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          I&apos;ve downloaded it: update now
        </Button>
        <Button variant="outline" disabled={stop.isPending} onClick={() => stop.mutate()}>
          Cancel the update
        </Button>
      </div>
    </div>
  );
}

/** "Backup taken first: “Before update to 1.5.0”, in the backup folder /srv/backups (kept)." */
function BackupUsed({ view, version }: { view: UpdatesView; version: string | null }) {
  const taken = view.backup_for;
  if (!taken || taken.version !== version) return null;
  const where = taken.where ? `in ${taken.where}${taken.kept ? " (kept)" : ""}` : "downloaded to this computer";
  return (
    <p className="text-sm text-muted-foreground">
      Backup taken first: &ldquo;{taken.label}&rdquo;, {where}.
    </p>
  );
}

function LastOutcome({ view }: { view: UpdatesView }) {
  const queryClient = useQueryClient();
  const dismiss = useMutation({
    mutationFn: updatesApi.cancelPreparing,
    meta: { handlesErrors: true },
    onSuccess: (next) => queryClient.setQueryData(updatesKey, next),
    onError: (error) => toast.error(errorMessage(error)),
  });
  const { run, preparing } = view;
  if (preparing?.error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>
          {preparing.action === "rollback" ? "The rollback to" : "The update to"} Keevah {preparing.version} didn&apos;t start
        </AlertTitle>
        <AlertDescription>
          <p>{preparing.error}</p>
          <Button variant="outline" size="sm" className="mt-2" disabled={dismiss.isPending} onClick={() => dismiss.mutate()}>
            Dismiss
          </Button>
        </AlertDescription>
      </Alert>
    );
  }
  if (!run?.outcome || !run.finished_at) return null;
  const back = run.action === "rollback";
  if (run.outcome === "succeeded") {
    const fresh = run.to === view.installed;
    return (
      <div className="space-y-1">
        <p className="text-sm text-muted-foreground">
          {back ? "Rolled back" : "Updated"} from Keevah {run.from} to {run.to} on {formatLocal(run.finished_at)}.
          {fresh && (
            <>
              {" "}
              <Button variant="link" className="h-auto p-0" onClick={() => window.location.reload()}>
                Reload the page
              </Button>{" "}
              if it still shows the old version.
            </>
          )}
        </p>
        {!back && <BackupUsed view={view} version={run.to} />}
        {!back && fresh && (
          <p className="text-sm text-muted-foreground">
            Problems with Keevah {run.to}?{" "}
            <Link to="/settings/version" className="font-medium text-foreground underline underline-offset-4">
              Roll back to {run.from}
            </Link>
          </p>
        )}
      </div>
    );
  }
  return (
    <Alert variant="destructive">
      <AlertTitle>
        {back
          ? run.outcome === "rolled_back"
            ? `Rolling back to Keevah ${run.to} failed, so Keevah ${run.from} was put back`
            : `Rolling back to Keevah ${run.to} failed`
          : run.outcome === "rolled_back"
            ? `The update to Keevah ${run.to} failed, so Keevah ${run.from} was put back`
            : `The update to Keevah ${run.to} failed`}
      </AlertTitle>
      <AlertDescription>
        <p>{run.detail}</p>
        <Log lines={view.log} />
      </AlertDescription>
    </Alert>
  );
}

function Log({ lines }: { lines: string[] }) {
  if (!lines.length) return null;
  return (
    <details className="w-full text-sm">
      <summary className="cursor-pointer py-1 font-medium">The update&apos;s log</summary>
      <pre className="mt-2 max-h-64 overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap text-foreground">
        {lines.join("\n")}
      </pre>
    </details>
  );
}

