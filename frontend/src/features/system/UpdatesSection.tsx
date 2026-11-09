// System health → Updates: what's installed, the newest release and what's in it, and installing it now or at a
// chosen time. While an update runs the page asks every few seconds. Keevah restarts partway through, so for a minute
// or two the requests fail; that's expected, and the page says it's restarting rather than showing an error.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClockIcon, DownloadIcon, RefreshCwIcon } from "lucide-react";
import { Fragment, useId, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { StateWord } from "@/components/common/badges";
import { CurrentPasswordField, PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { updatesApi, updatesKey, updatesQuery, type ReleaseNote, type UpdatesView } from "./api";
import { formatLocal, localInputToUtc, tomorrowAtTwo, underWay } from "./updates";

const FOLLOW_EVERY_MS = 3_000;

export function UpdatesSection() {
  const queryClient = useQueryClient();
  const updates = useQuery({
    ...updatesQuery(),
    refetchInterval: (query) => (underWay(query.state.data) ? FOLLOW_EVERY_MS : false),
  });
  const [dialog, setDialog] = useState<"now" | "schedule" | null>(null);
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
      description="New releases of Keevah, and what's in them. Install the newest now, or at a time you choose."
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
            <Progress view={view} restarting={updates.isError} />
          ) : (
            <>
              <LastOutcome view={view} />
              <Available
                view={view}
                onUpdateNow={() => setDialog("now")}
                onSchedule={() => setDialog("schedule")}
                onCancel={() => cancel.mutate()}
                cancelling={cancel.isPending}
              />
              <GitHubAccess view={view} />
            </>
          )}
        </div>
      )}
      {view?.latest && (
        <UpdateDialog
          view={view}
          mode={dialog}
          onOpenChange={(open) => !open && setDialog(null)}
          onDone={(next) => {
            queryClient.setQueryData(updatesKey, next);
            setDialog(null);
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
}: {
  view: UpdatesView;
  onUpdateNow: () => void;
  onSchedule: () => void;
  onCancel: () => void;
  cancelling: boolean;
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
                {scheduled.by && <span className="text-muted-foreground">, scheduled by {scheduled.by}</span>}.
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
          <WhatsNew notes={view.notes} />
        </>
      )}
    </div>
  );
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
        <h3 id={`${id}-title`} className="text-sm font-semibold">
          GitHub access
        </h3>
        <p className="text-sm text-muted-foreground">
          Needed while the repository is private. Make a token on GitHub under Settings → Developer settings → Personal
          access tokens → Fine-grained tokens, with access to only Keevah-Core and Contents: Read-only.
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
        <FieldLabel htmlFor={`${id}-token`}>{saved.configured ? "New token" : "Token"}</FieldLabel>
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
        <FieldDescription id={`${id}-token-hint`}>Tried with GitHub first: a token GitHub turns away isn&apos;t saved.</FieldDescription>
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

function WhatsNew({ notes }: { notes: ReleaseNote[] }) {
  if (!notes.length) return null;
  return (
    <div className="space-y-4 border-t pt-4">
      <h3 className="text-sm font-semibold">What&apos;s new</h3>
      {notes.map((note) => (
        <article key={note.version} aria-label={`Keevah ${note.version}`} className="space-y-2 text-sm">
          <h4 className="font-medium">
            Keevah {note.version}
            {note.date && <span className="font-normal text-muted-foreground"> · {note.date}</span>}
          </h4>
          <Notes body={note.body} />
        </article>
      ))}
    </div>
  );
}

/** The changelog's Markdown, as much of it as the changelog uses: headings, bullets, bold and code. */
function Notes({ body }: { body: string }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];
  const flush = () => {
    if (items.length) {
      blocks.push(
        <ul key={blocks.length} className="list-disc space-y-1 pl-5">
          {items.map((item, i) => (
            <li key={i}>{inline(item)}</li>
          ))}
        </ul>,
      );
    }
    items = [];
  };
  for (const raw of body.split("\n")) {
    const line = raw.trimEnd();
    const bullet = /^\s*- (.*)$/.exec(line);
    if (bullet) {
      items.push(bullet[1]!);
    } else if (/^\s{2,}\S/.test(line) && items.length) {
      items[items.length - 1] += ` ${line.trim()}`; // a bullet's continuation line
    } else {
      flush();
      const heading = /^#{3,4} (.*)$/.exec(line);
      if (heading) blocks.push(<h5 key={blocks.length} className="pt-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">{heading[1]}</h5>);
      else if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line)}</p>);
    }
  }
  flush();
  return <div className="space-y-2">{blocks}</div>;
}

function inline(text: string): ReactNode {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-medium">{part.slice(2, -2)}</strong>
    ) : part.startsWith("`") && part.endsWith("`") ? (
      <code key={i} className="rounded bg-muted px-1 font-mono text-xs">{part.slice(1, -1)}</code>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}

const STEPS = [
  { key: "backing_up", label: "Backing up" },
  { key: "fetching", label: "Getting the release" },
  { key: "installing", label: "Installing and restarting" },
] as const;

function Progress({ view, restarting }: { view: UpdatesView; restarting: boolean }) {
  const { preparing, run } = view;
  const version = run?.to ?? preparing?.version;
  const current = run?.step === "rolling_back" ? "rolling_back" : (run?.step ?? (preparing?.step === "backing_up" ? "backing_up" : "fetching"));
  const order = STEPS.map((step) => step.key as string);
  const steps = view.backups ? STEPS : STEPS.filter((step) => step.key !== "backing_up");
  const status = restarting
    ? "Keevah is restarting. This page carries on once it's back."
    : current === "rolling_back"
      ? "The install failed. Putting the previous version back."
      : `Updating to Keevah ${version}. The dashboard is unavailable for a minute or two while Keevah restarts.`;
  return (
    <div className="space-y-4">
      <p role="status" className="flex items-center gap-2 text-sm font-medium">
        <Spinner aria-hidden="true" />
        {status}
      </p>
      <ol className="space-y-1.5 text-sm" aria-label="Update steps">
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

function LastOutcome({ view }: { view: UpdatesView }) {
  const { run, preparing } = view;
  if (preparing?.error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>The update to Keevah {preparing.version} didn&apos;t start</AlertTitle>
        <AlertDescription>{preparing.error}</AlertDescription>
      </Alert>
    );
  }
  if (!run?.outcome || !run.finished_at) return null;
  if (run.outcome === "succeeded") {
    const fresh = run.to === view.installed;
    return (
      <p className="text-sm text-muted-foreground">
        Updated from Keevah {run.from} to {run.to} on {formatLocal(run.finished_at)}.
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
    );
  }
  return (
    <Alert variant="destructive">
      <AlertTitle>
        {run.outcome === "rolled_back"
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

const nowSchema = z.object({ current_password: z.string().min(1, "Enter your password."), at: z.string() });
type DialogValues = z.infer<typeof nowSchema>;
const FIELDS = ["current_password", "at"] as const;

function UpdateDialog({
  view,
  mode,
  onOpenChange,
  onDone,
}: {
  view: UpdatesView;
  mode: "now" | "schedule" | null;
  onOpenChange: (open: boolean) => void;
  onDone: (next: UpdatesView) => void;
}) {
  return (
    <Dialog open={mode !== null} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        {mode && <UpdateForm key={mode} view={view} mode={mode} onDone={onDone} />}
      </DialogContent>
    </Dialog>
  );
}

function UpdateForm({ view, mode, onDone }: { view: UpdatesView; mode: "now" | "schedule"; onDone: (next: UpdatesView) => void }) {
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
