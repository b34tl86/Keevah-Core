// Back up now, on System health → Backups and Settings → Backups (super admins). The button opens a dialog: what to
// include (everything, or one organisation), where to save it (the backup location, a download, or both), a label
// and Keep. The API answers 202 once the backup has started; the page then asks every few seconds and shows its
// step and size so far until the last backup changes, then how it went. The dialog shows the same and can be
// closed at any time: the backup carries on, and the page keeps following it. A backup running that this page
// didn't start (the nightly one, another super admin's) is followed the same way.
import { useQuery } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { cn } from "cn";
import { StateWord } from "@/components/common/badges";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { tenantsQuery } from "@/features/tenants/api";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatSize } from "@/lib/format";
import type { BackupDestination, BackupProgress, BackupScope } from "@/types/api";
import { backupsApi, readyToDownload, systemKeys, type BackupPreflight } from "./api";
import { AGAIN_LATER, isRunning, type BackUpNowState, type Notice } from "./use-back-up-now";

const LABEL_MAX = 120;

/** The Back up now button, its caption, the lines that follow a run, and the dialog. */
export function BackUpNowPanel({ now, stale, caption }: { now: BackUpNowState; stale?: ReactNode; caption: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button
          variant="outline"
          onClick={() => {
            if (!now.busy) setOpen(true); // one at a time; the button says so with aria-disabled
          }}
          aria-disabled={now.busy || undefined}
          className={cn(now.busy && "cursor-not-allowed opacity-50 hover:bg-background dark:hover:bg-input/30")}
        >
          {now.pending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Back up now
        </Button>
        <p className="text-sm text-muted-foreground">{caption}</p>
      </div>
      {/* Announced as it changes: started, its steps, then how it went. */}
      <div role="status" className="space-y-1 text-sm">
        {now.pending && <span className="sr-only">Starting a backup…</span>}
        {now.notice && <NoticeLines notice={now.notice} running={now.running} />}
        {stale}
      </div>
      <BackUpNowDialog open={open} onOpenChange={setOpen} now={now} />
    </div>
  );
}

const PHASES: Record<string, string> = {
  preparing: "Preparing",
  encrypting: "Encrypting",
  saving: "Saving",
};

function phaseWords(running: BackupProgress | null): string | null {
  if (!running) return null;
  const step =
    running.phase === "saving"
      ? running.destination === "download"
        ? "Getting the download ready"
        : "Saving to the backup location"
      : PHASES[running.phase] ?? "Working";
  return running.bytes !== null && running.bytes !== undefined ? `${step}, ${formatSize(running.bytes)} so far` : step;
}

export function NoticeLines({ notice, running }: { notice: Notice; running: BackupProgress | null }) {
  if (notice.kind === "following") {
    const step = phaseWords(running);
    return (
      <>
        <p className="flex flex-wrap items-center gap-x-2">
          <StateWord tone="progress">{notice.found ? "A backup is already running." : "Backing up…"}</StateWord>
          <span className="text-muted-foreground">Its result shows here when it's done.</span>
        </p>
        {step && <p className="pl-3.5 text-muted-foreground tabular-nums">{step}.</p>}
      </>
    );
  }
  if (notice.kind === "no_result") {
    return (
      <p className="flex flex-wrap items-center gap-x-2">
        <StateWord tone="warning">No result after 15 minutes.</StateWord>
        <span className="text-muted-foreground">It may still be running: reload this page later, or check the server log.</span>
      </p>
    );
  }
  const { run } = notice;
  return (
    <>
      <p>{run.ok ? <StateWord tone="success">Backup finished</StateWord> : <StateWord tone="danger">Backup failed</StateWord>}</p>
      {run.detail && <p className="pl-3.5 break-words text-muted-foreground">{run.detail}</p>}
      {!run.ok && (
        <p className="pl-3.5 text-muted-foreground">Check Settings → Backups, then try again.</p>
      )}
      {run.ok && run.download && <DownloadLink name={run.download.name} sha256={run.download.sha256} size={run.download.size_bytes} />}
    </>
  );
}

/** A plain link, so the browser saves the file as it arrives (nothing held in the page's memory). */
export function DownloadLink({ name, sha256, size, compact }: { name: string; sha256?: string | null; size?: number | null; compact?: boolean }) {
  const href = backupsApi.downloadUrl(name);
  return (
    <div className={cn("space-y-1", !compact && "pt-1 pl-3.5")}>
      <Button asChild variant="outline" size="sm">
        <a
          href={href}
          download={name}
          onClick={(event) => {
            event.preventDefault();
            void readyToDownload().then(() => window.location.assign(href));
          }}
        >
          <DownloadIcon data-icon="inline-start" aria-hidden="true" />
          Download{size ? ` (${formatSize(size)})` : ""}
          <span className="sr-only"> {name}</span>
        </a>
      </Button>
      {sha256 && !compact && (
        <p className="text-xs text-muted-foreground">
          Encrypted, as it's kept. SHA-256 <span className="font-mono break-all">{sha256}</span>
        </p>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ the dialog

interface Choice {
  scope: BackupScope;
  organisation: string;
  destination: BackupDestination;
  label: string;
  keep: boolean;
}

const FIRST: Choice = { scope: "everything", organisation: "", destination: "location", label: "", keep: false };

export function BackUpNowDialog({ open, onOpenChange, now }: { open: boolean; onOpenChange: (open: boolean) => void; now: BackUpNowState }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {/* Mounted with the dialog, so each opening starts from the defaults. */}
        {open && <BackUpNowForm now={now} onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function BackUpNowForm({ now, onClose }: { now: BackUpNowState; onClose: () => void }) {
  const id = useId();
  const [choice, setChoice] = useState<Choice>(FIRST);
  const [errors, setErrors] = useState<Partial<Record<"organisation_id" | "label" | "keep", string>>>({});
  const [formError, setFormError] = useState<string | null>(null);
  // Started from this dialog (or followed from it): it shows the run instead of the form.
  const [started, setStarted] = useState(false);

  const orgId = choice.scope === "organisation" && choice.organisation ? Number(choice.organisation) : undefined;
  const ready = choice.scope === "everything" || orgId !== undefined;
  const tenants = useQuery({ ...tenantsQuery(), enabled: choice.scope === "organisation" });
  const preflight = useQuery({
    queryKey: [...systemKeys.backups, "preflight", choice.scope, orgId ?? null, choice.destination],
    queryFn: ({ signal }) =>
      backupsApi.preflight({ scope: choice.scope, organisation_id: orgId, destination: choice.destination }, signal),
    enabled: ready && !started,
    staleTime: 0,
  });
  const check = preflight.data;
  const keptFull = !!check && check.kept >= check.kept_max;
  const canKeep = choice.destination !== "download" && !keptFull;

  const set = <K extends keyof Choice>(key: K, value: Choice[K]) => {
    setChoice((c) => ({ ...c, [key]: value }));
    setErrors({});
    setFormError(null);
  };

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormError(null);
    if (choice.scope === "organisation" && !orgId) {
      setErrors({ organisation_id: "Choose the organisation to back up." });
      document.getElementById(`${id}-org`)?.focus();
      return;
    }
    if (choice.label.trim().length > LABEL_MAX) {
      setErrors({ label: `Use up to ${LABEL_MAX} characters.` });
      document.getElementById(`${id}-label`)?.focus();
      return;
    }
    try {
      await now.start({
        scope: choice.scope,
        ...(orgId ? { organisation_id: orgId } : {}),
        destination: choice.destination,
        ...(choice.label.trim() ? { label: choice.label.trim() } : {}),
        keep: canKeep && choice.keep,
      });
      setStarted(true);
    } catch (error) {
      if (isRunning(error)) {
        setStarted(true); // the hook follows the one running
        return;
      }
      const fields = error instanceof ApiError ? error.fieldErrors : {};
      if (Object.keys(fields).length) {
        setErrors(fields);
        return;
      }
      setFormError(isStatus(error, 429) ? AGAIN_LATER : errorMessage(error));
    }
  };

  if (started) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle>Back up now</DialogTitle>
          <DialogDescription>You can close this: the backup carries on, and the page shows how it went.</DialogDescription>
        </DialogHeader>
        <div role="status" className="space-y-1 text-sm">
          {now.notice ? <NoticeLines notice={now.notice} running={now.running} /> : <span>Starting a backup…</span>}
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Close
          </Button>
        </DialogFooter>
      </div>
    );
  }

  const blocked = !!check && (check.running || check.wait_seconds !== null || !check.enough || !check.configured);
  return (
    <form onSubmit={(event) => void onSubmit(event)} noValidate className="grid gap-5">
      <DialogHeader>
        <DialogTitle>Back up now</DialogTitle>
        <DialogDescription>
          An encrypted backup, made now. It's encrypted to the key in Settings → Backups, like the scheduled ones; the
          private key is never in it.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <Choices
        legend="What to include"
        name={`${id}-scope`}
        value={choice.scope}
        onChange={(scope) => set("scope", scope)}
        choices={[
          { value: "everything", label: "Everything", hint: "The whole server, as the scheduled backups." },
          { value: "organisation", label: "One organisation", hint: "Its data and files only. It can't be restored on its own yet." },
        ]}
      />
      {choice.scope === "organisation" && (
        <Field data-invalid={!!errors.organisation_id}>
          <FieldLabel htmlFor={`${id}-org`}>Organisation</FieldLabel>
          <NativeSelect
            id={`${id}-org`}
            value={choice.organisation}
            onChange={(e) => set("organisation", e.target.value)}
            aria-invalid={!!errors.organisation_id}
            aria-describedby={errors.organisation_id ? `${id}-org-err` : undefined}
          >
            <option value="">{tenants.isPending ? "Loading…" : "Choose an organisation"}</option>
            {(tenants.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </NativeSelect>
          {tenants.isError && <FieldDescription>Couldn't load the organisations. Close this and try again.</FieldDescription>}
          <FieldError id={`${id}-org-err`}>{errors.organisation_id}</FieldError>
        </Field>
      )}

      <Choices
        legend="Where to save it"
        name={`${id}-dest`}
        value={choice.destination}
        onChange={(destination) => set("destination", destination)}
        choices={[
          { value: "location", label: "The backup location" },
          { value: "download", label: "Download to this computer", hint: "Ready for an hour, then removed from the server." },
          { value: "both", label: "Both" },
        ]}
      />

      <Field data-invalid={!!errors.label}>
        <FieldLabel htmlFor={`${id}-label`}>Label (optional)</FieldLabel>
        <Input
          id={`${id}-label`}
          value={choice.label}
          maxLength={LABEL_MAX}
          onChange={(e) => set("label", e.target.value)}
          placeholder="Before moving to the new server"
          autoComplete="off"
          aria-invalid={!!errors.label}
          aria-describedby={`${id}-label-desc${errors.label ? ` ${id}-label-err` : ""}`}
        />
        <FieldDescription id={`${id}-label-desc`}>Shown in the list of backups and in the email.</FieldDescription>
        <FieldError id={`${id}-label-err`}>{errors.label}</FieldError>
      </Field>

      <div className="space-y-1">
        <label className={cn("flex items-center gap-2 select-none", canKeep ? "cursor-pointer" : "cursor-not-allowed opacity-60")}>
          <Checkbox
            id={`${id}-keep`}
            checked={canKeep && choice.keep}
            disabled={!canKeep}
            onCheckedChange={(checked) => set("keep", !!checked)}
            aria-describedby={`${id}-keep-desc`}
          />
          <span className="text-sm font-medium">Keep this backup</span>
        </label>
        <p id={`${id}-keep-desc`} className="pl-6 text-xs text-muted-foreground">
          {choice.destination === "download"
            ? "Only a backup saved to the backup location can be kept."
            : keptFull
              ? `${check.kept_max} backups are kept already, the most there can be. Unpin one in Settings → Backups first.`
              : `Automatic clean-up leaves it alone until you unpin it. Up to ${check?.kept_max ?? 10} can be kept${check ? `; ${check.kept} are now` : ""}.`}
        </p>
        <FieldError>{errors.keep}</FieldError>
      </div>

      <Preflight check={check} loading={preflight.isFetching && !check} failed={preflight.isError} onFollow={() => {
        now.follow();
        setStarted(true);
      }} />

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={now.pending || blocked}>
          {now.pending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {now.pending ? "Starting…" : "Start backup"}
        </Button>
      </DialogFooter>
    </form>
  );
}

function Preflight({
  check,
  loading,
  failed,
  onFollow,
}: {
  check: BackupPreflight | undefined;
  loading: boolean;
  failed: boolean;
  onFollow: () => void;
}) {
  if (loading) return <p className="text-sm text-muted-foreground">Checking there's room…</p>;
  if (failed || !check) return null;
  if (!check.configured) {
    return <p className="text-sm text-destructive">Backups aren't set up: choose where they go and the key in Settings → Backups.</p>;
  }
  if (check.running) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <StateWord tone="progress">A backup is running now.</StateWord>
        <span className="text-muted-foreground">Only one runs at a time.</span>
        <Button type="button" variant="outline" size="sm" onClick={onFollow}>
          Follow it
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-1 text-sm">
      {check.estimated_bytes !== null && (
        <p className="text-muted-foreground">About {formatSize(check.estimated_bytes)} to copy before compression.</p>
      )}
      {check.warning && <p className={check.enough ? "text-muted-foreground" : "text-destructive"}>{check.warning}</p>}
      {check.wait_seconds !== null && (
        <p className="text-destructive">
          A backup was started in the last 10 minutes. You can start another in{" "}
          {Math.max(1, Math.ceil(check.wait_seconds / 60))} {Math.ceil(check.wait_seconds / 60) <= 1 ? "minute" : "minutes"}.
        </p>
      )}
    </div>
  );
}

/** A radio group: a fieldset with its legend, one native radio per choice (arrow keys move between them). */
export function Choices<T extends string>({
  legend,
  name,
  value,
  onChange,
  choices,
}: {
  legend: string;
  name: string;
  value: T;
  onChange: (value: T) => void;
  choices: Array<{ value: T; label: string; hint?: string }>;
}) {
  return (
    <fieldset className="min-w-0 space-y-2">
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      {choices.map((choice) => {
        const hintId = choice.hint ? `${name}-${choice.value}-hint` : undefined;
        return (
          <label key={choice.value} className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 sm:min-h-0">
            <input
              type="radio"
              name={name}
              value={choice.value}
              checked={choice.value === value}
              onChange={() => onChange(choice.value)}
              aria-describedby={hintId}
              className="mt-0.5 size-4 shrink-0 accent-primary"
            />
            <span className="min-w-0">
              <span className="block text-sm font-medium">{choice.label}</span>
              {choice.hint && (
                <span id={hintId} className="block text-xs text-muted-foreground">
                  {choice.hint}
                </span>
              )}
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}