// Settings → Version (super admins): the version installed, the earlier versions Keevah can go back to (the last
// two installed from System health → Updates), and automatic rollback. Rolling back asks which data to keep: today's
// (only the code goes back; offered when that version runs on today's data) or the backup taken before the update
// (with its private key, used once). The rollback's progress shows here and on System health → Updates.
// On installations without the installer's updater (the downloadable packages), it says to install the previous
// release's package instead.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { HistoryIcon } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { CurrentPasswordField, PasswordInput } from "@/components/common/PasswordInput";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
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
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useReturnFocus } from "@/hooks/use-return-focus";
import { ApiError, errorMessage } from "@/lib/errors";
import { formatDate, pluralize } from "@/lib/format";
import {
  updatesApi,
  updatesKey,
  updatesQuery,
  versionsKey,
  versionsQuery,
  type RollbackData,
  type RollbackTarget,
  type VersionsView,
} from "./api";
import { Choices } from "./BackUpNow";
import { formatLocal, underWay } from "./updates";
import { UpdateProgress } from "./UpdatesSection";
import { PAGE_COLUMN } from "@/components/common/layout";
import { InfoTip } from "@/components/common/InfoTip";

const FOLLOW_EVERY_MS = 3_000;

export function VersionPage() {
  const versions = useQuery(versionsQuery());
  const updates = useQuery({ ...updatesQuery(), refetchInterval: (q) => (underWay(q.state.data) ? FOLLOW_EVERY_MS : false) });
  const [target, setTarget] = useState<RollbackTarget | null>(null);
  const view = versions.data;
  const busy = underWay(updates.data);

  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader title="Version" description="The version of Keevah installed here, and the earlier versions you can go back to if an update causes problems." />
      {versions.isError ? (
        <ErrorState error={versions.error} title="Couldn't load the versions" onRetry={() => void versions.refetch()} />
      ) : !view ? (
        <Skeleton className="h-48" aria-hidden="true" />
      ) : !view.available ? (
        <Section id="version" title="Installed">
          <div className="space-y-2 text-sm">
            <p>
              Keevah <span className="font-medium tabular-nums">{view.installed}</span> is installed.
            </p>
            <p className="text-muted-foreground">
              This installation is updated by installing a new package, so it&apos;s rolled back the same way: install the
              previous release&apos;s package over this one. Your data is kept.{" "}
              <a href={view.releases_url} target="_blank" rel="noreferrer" className="font-medium text-foreground underline underline-offset-4">
                Keevah releases
              </a>
            </p>
          </div>
        </Section>
      ) : (
        <>
          <Section id="version" title="Installed">
            <div className="space-y-4">
              <p className="text-sm">
                Keevah <span className="font-medium tabular-nums">{view.installed}</span>
                {view.installed_at ? <span className="text-muted-foreground">, installed {formatLocal(view.installed_at)}</span> : null}.
              </p>
              {busy && updates.data && <UpdateProgress view={updates.data} restarting={updates.isError} />}
            </div>
          </Section>

          <Section
            id="earlier-versions"
            title="Earlier versions"
            info="The last two versions installed from System health → Updates."
            description="Rolling back restarts Keevah on that version and checks it's healthy; calls that start meanwhile go to the fallback extension."
          >
            {view.targets.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No earlier version to go back to yet. Versions installed from{" "}
                <Link to="/system#updates" className="font-medium text-foreground underline underline-offset-4">
                  System health → Updates
                </Link>{" "}
                appear here.
              </p>
            ) : (
              <ul className="divide-y rounded-lg border">
                {view.targets.map((t) => (
                  <li key={t.version} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium tabular-nums">Keevah {t.version}</p>
                      <p className="text-muted-foreground">
                        {t.installed_at ? `Installed ${formatLocal(t.installed_at)}` : "Installed before updates were recorded"}
                        {t.by ? ` by ${t.by}` : ""}.{!t.compatible && " Can go back only by restoring the backup taken before the update."}
                      </p>
                    </div>
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => setTarget(t)} aria-label={`Roll back to Keevah ${t.version}`}>
                      <HistoryIcon data-icon="inline-start" aria-hidden="true" />
                      Roll back
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <AutoRollback view={view} />
          <RollbackDialog view={view} target={target} onClose={() => setTarget(null)} />
        </>
      )}
    </div>
  );
}

function AutoRollback({ view }: { view: VersionsView }) {
  const queryClient = useQueryClient();
  const id = useId();
  const save = useMutation({
    mutationFn: (enabled: boolean) => updatesApi.setAutoRollback(enabled),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(versionsKey, next);
      toast.success(next.auto_rollback ? "Automatic rollback is on." : "Automatic rollback is off.");
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <Section id="auto-rollback" title="Automatic rollback">
      <div className="flex items-start gap-1">
        <label className="flex cursor-pointer items-start gap-3 text-sm select-none">
          <Checkbox
            id={`${id}-auto`}
            className="mt-0.5"
            checked={view.auto_rollback}
            disabled={save.isPending}
            onCheckedChange={(checked) => save.mutate(!!checked)}
            aria-describedby={`${id}-auto-hint`}
          />
          <span className="font-medium">Roll back by itself when an update fails its health check</span>
        </label>
        <InfoTip label="Automatic rollback" id={`${id}-auto-hint`} className="-mt-0.5">
          If Keevah doesn&apos;t answer, or its services don&apos;t start, after an update, the version before is put back.
          Only the code goes back: the data is kept. Super admins are emailed. Off: the new version stays, and the update
          is reported as failed.
        </InfoTip>
      </div>
    </Section>
  );
}

function RollbackDialog({ view, target, onClose }: { view: VersionsView; target: RollbackTarget | null; onClose: () => void }) {
  const returnFocus = useReturnFocus();
  return (
    <Dialog open={target !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent {...returnFocus} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {target && <RollbackForm key={target.version} view={view} target={target} onDone={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function RollbackForm({ view, target, onDone }: { view: VersionsView; target: RollbackTarget; onDone: () => void }) {
  const id = useId();
  const queryClient = useQueryClient();
  const canRestore = !!target.backup && view.restore_helper;
  const [data, setData] = useState<RollbackData>(target.compatible ? "keep" : "restore");
  const [key, setKey] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ key?: string; current_password?: string; data?: string }>({});
  const [formError, setFormError] = useState<string | null>(null);

  const go = useMutation({
    mutationFn: () => updatesApi.rollback({ version: target.version, data, current_password: password, ...(data === "restore" ? { key } : {}) }),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(updatesKey, next);
      void queryClient.invalidateQueries({ queryKey: versionsKey });
      toast.success(`Rolling back to Keevah ${target.version}. The dashboard restarts in a few minutes.`);
      onDone();
    },
    onError: (error) => {
      const fields = error instanceof ApiError ? error.fieldErrors : {};
      if (Object.keys(fields).length) setErrors(fields);
      else setFormError(errorMessage(error));
    },
  });

  const blocked = !target.compatible && !canRestore;
  const since = target.backup?.at ? formatDate(target.backup.at) : null;
  const lost =
    target.calls_since === null
      ? "Calls and changes made since the backup are lost."
      : `${pluralize(target.calls_since, "call")} and every other change since ${since ?? "the backup"} are lost.`;

  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setFormError(null);
        const next: typeof errors = {};
        if (!password) next.current_password = "Enter your password.";
        if (data === "restore" && !key.trim().toUpperCase().startsWith("AGE-SECRET-KEY-1")) {
          next.key = "Paste the private key; it starts with AGE-SECRET-KEY-1.";
        }
        setErrors(next);
        if (Object.keys(next).length === 0) go.mutate();
      }}
    >
      <DialogHeader>
        <DialogTitle>Roll back to Keevah {target.version}?</DialogTitle>
        <DialogDescription>
          Keevah {target.version} replaces {view.installed}. Keevah restarts, so the dashboard is unavailable for a few
          minutes and calls that start meanwhile go to the fallback extension. Keevah checks it&apos;s healthy on{" "}
          {target.version} before saying it worked; if it isn&apos;t, {view.installed} is put back.
        </DialogDescription>
      </DialogHeader>

      {!target.compatible && (
        <Alert>
          <AlertDescription>
            {target.reason} So Keevah {target.version} can&apos;t run on today&apos;s data: only restoring the backup taken
            before the update goes back to it.
          </AlertDescription>
        </Alert>
      )}

      {blocked ? (
        <p className="text-sm text-destructive">
          {target.backup
            ? "This server has no restore helper (it wasn't set up with the installer), so the backup can't be restored from here."
            : "No backup was taken before that update, so Keevah can't go back to this version from here."}
        </p>
      ) : (
        <Choices<RollbackData>
          legend="Data"
          name={`${id}-data`}
          value={data}
          onChange={setData}
          choices={[
            ...(target.compatible
              ? [{ value: "keep" as const, label: "Keep today's data", hint: "Only the code goes back. Calls, settings and changes since the update stay." }]
              : []),
            ...(canRestore
              ? [{ value: "restore" as const, label: "Restore the backup taken before the update", hint: `“${target.backup!.label ?? target.backup!.name}”. ${lost}` }]
              : []),
          ]}
        />
      )}
      {errors.data && <p className="text-sm text-destructive">{errors.data}</p>}

      {!blocked && data === "restore" && (
        <Field data-invalid={!!errors.key}>
          <FieldLabel htmlFor={`${id}-key`}>The backup&apos;s private key</FieldLabel>
          <PasswordInput
            id={`${id}-key`}
            value={key}
            onChange={(e) => setKey(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            className="font-mono text-sm"
            aria-invalid={!!errors.key}
            aria-describedby={`${id}-key-hint${errors.key ? ` ${id}-key-error` : ""}`}
          />
          <FieldDescription id={`${id}-key-hint`}>Used once to open and check the backup, never stored.</FieldDescription>
          <FieldError id={`${id}-key-error`}>{errors.key}</FieldError>
        </Field>
      )}

      {!blocked && (
        <CurrentPasswordField
          id={`${id}-password`}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.current_password}
        />
      )}

      <FormError message={formError} />

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        {!blocked && (
          <Button type="submit" variant="destructive" disabled={go.isPending}>
            {go.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {go.isPending && data === "restore" ? "Checking the backup…" : `Roll back to ${target.version}`}
          </Button>
        )}
      </DialogFooter>
    </form>
  );
}
