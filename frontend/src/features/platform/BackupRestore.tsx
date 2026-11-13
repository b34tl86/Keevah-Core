// Settings → Backups: the list of backups, and restoring one. A restore is three steps: pick a backup (from the list,
// or upload a file in parts), check it with the private key (used once, never stored), then confirm with your
// password. The restore helper then stops Keevah, swaps the files in and starts it again; the page follows it.
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { PinIcon, PinOffIcon, UploadIcon } from "lucide-react";
import { useId, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { cn } from "cn";
import { StateWord } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { CurrentPasswordField, PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, type ApiError } from "@/lib/errors";
import { formatDateTimeWithZone, formatSize } from "@/lib/format";
import {
  backupKeys,
  backupListQuery,
  backupsApi,
  restoreStateQuery,
  type BackupListItem,
  type RestoreState,
  type RestoreSummary,
} from "@/features/system/api";
import { DownloadLink } from "@/features/system/BackUpNow";
import { InfoTip } from "@/components/common/InfoTip";

const FOLLOW_EVERY_MS = 3_000;
const TRIGGERS: Record<string, string> = {
  nightly: "Scheduled",
  requested: "Back up now",
  "start-up": "At start-up",
  update: "Before an update",
  "command line": "Command line",
};

type Source = { kind: "backup"; name: string; at: string | null } | { kind: "upload"; id: string; fileName: string };

type Filter = "all" | "scheduled" | "manual" | "kept";
const FILTERS: Array<{ value: Filter; label: string }> = [
  { value: "all", label: "All" },
  { value: "scheduled", label: "Scheduled" },
  { value: "manual", label: "Manual" },
  { value: "kept", label: "Kept" },
];
const EMPTY: Record<Filter, string> = {
  all: "No backups yet.",
  scheduled: "No scheduled backups here.",
  manual: "No manual backups here. Make one with Back up now.",
  kept: "No kept backups. Keep one to leave it out of automatic clean-up.",
};

function matches(item: BackupListItem, filter: Filter): boolean {
  if (filter === "manual") return !!item.manual;
  if (filter === "scheduled") return !item.manual;
  if (filter === "kept") return !!item.kept;
  return true;
}

/** Manual (who made it, its label, one organisation's) or how a scheduled one started; and a pin when kept. */
function Kind({ item }: { item: BackupListItem }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      {item.manual ? (
        <span className="font-medium text-foreground">Manual</span>
      ) : (
        <span>{item.trigger ? TRIGGERS[item.trigger] ?? item.trigger : "Scheduled"}</span>
      )}
      {item.manual && item.by && <span>by {item.by}</span>}
      {item.scope === "organisation" && <span>· {item.organisation ? `${item.organisation} only` : "One organisation"}</span>}
      {item.label && <span className="break-words text-foreground">“{item.label}”</span>}
      {item.kept && (
        <span className="inline-flex items-center gap-1 font-medium text-foreground">
          <PinIcon className="size-3.5" aria-hidden="true" />
          Kept
        </span>
      )}
    </span>
  );
}

function ListFilter({ value, onChange }: { value: Filter; onChange: (value: Filter) => void }) {
  const name = useId();
  return (
    <fieldset className="min-w-0">
      <legend className="sr-only">Show</legend>
      <div className="flex w-full overflow-hidden rounded-lg border bg-card sm:w-fit">
        {FILTERS.map((choice) => (
          <label
            key={choice.value}
            className={cn(
              "flex min-h-11 flex-1 cursor-pointer items-center justify-center px-3 py-1.5 text-center text-sm whitespace-nowrap transition-colors sm:min-h-0 sm:flex-none sm:py-[5px]",
              "has-focus-visible:outline-2 has-focus-visible:-outline-offset-4 has-focus-visible:outline-current",
              choice.value === value
                ? "bg-primary font-semibold text-primary-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            <input
              type="radio"
              className="sr-only"
              name={name}
              value={choice.value}
              checked={choice.value === value}
              onChange={() => onChange(choice.value)}
            />
            {choice.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** The list of backups, with `backUpNow` (making one) at its head, then Restore. */
export function BackupListSection({ backUpNow }: { backUpNow?: ReactNode }) {
  const queryClient = useQueryClient();
  const list = useQuery(backupListQuery());
  const restoreState = useQuery(restoreStateQuery());
  const [source, setSource] = useState<Source | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [pinError, setPinError] = useState<string | null>(null);
  const restoreRef = useRef<HTMLDivElement>(null);
  const shown = (list.data?.items ?? []).filter((item) => matches(item, filter));

  const pin = useMutation({
    mutationFn: ({ name, keep }: { name: string; keep: boolean }) => (keep ? backupsApi.keep(name) : backupsApi.unpin(name)),
    meta: { handlesErrors: true },
    onMutate: () => setPinError(null),
    onSuccess: (_result, { keep }) => {
      toast.success(keep ? "Backup kept. Automatic clean-up leaves it alone until you unpin it." : "Backup unpinned.");
      void queryClient.invalidateQueries({ queryKey: backupKeys.list });
    },
    onError: (error) => {
      setPinError(errorMessage(error));
      void queryClient.invalidateQueries({ queryKey: backupKeys.list });
    },
  });

  const pick = (item: BackupListItem) => {
    if (!item.name) return;
    setSource({ kind: "backup", name: item.name, at: item.at });
    restoreRef.current?.scrollIntoView({ block: "start" });
    restoreRef.current?.querySelector<HTMLInputElement>("input")?.focus();
  };

  return (
    <>
      <Section
        id="backup-list"
        title="Backups"
        description={`${list.data?.location ? `In ${list.data.location}, newest first.` : "Newest first."}${list.data?.kept_max ? ` ${list.data.kept ?? 0} of ${list.data.kept_max} kept out of automatic clean-up.` : ""}`}
      >
        {backUpNow && <div className="mb-4 border-b pb-4">{backUpNow}</div>}
        {list.isError ? (
          <ErrorState error={list.error} title="Couldn't list the backups" onRetry={() => void list.refetch()} />
        ) : list.isPending ? (
          <Skeleton className="h-24" aria-hidden="true" />
        ) : (
          <>
            {list.data.error && (
              <p role="alert" className="mb-3 text-sm text-destructive">
                {list.data.error}
              </p>
            )}
            {list.data.items.length === 0 ? (
              <p className="text-sm text-muted-foreground">No backups yet.</p>
            ) : (
              <div className="space-y-3">
                <ListFilter value={filter} onChange={setFilter} />
                {pinError && (
                  <p role="alert" className="text-sm text-destructive">
                    {pinError}
                  </p>
                )}
                {shown.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{EMPTY[filter]}</p>
                ) : (
                  <ul className="divide-y rounded-[4.8px] border">
                    {shown.map((item, i) => (
                      <li key={item.name ?? `failed-${i}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm">
                        <span className="min-w-[11rem] font-medium tabular-nums">
                          {item.at ? <time dateTime={item.at}>{formatDateTimeWithZone(item.at)}</time> : "—"}
                        </span>
                        <span className="min-w-[5rem] tabular-nums text-muted-foreground">
                          {item.size_bytes !== null ? formatSize(item.size_bytes) : "—"}
                        </span>
                        <span className="min-w-[6rem]">
                          {item.ok ? <StateWord tone="success">Saved</StateWord> : <StateWord tone="danger">Failed</StateWord>}
                        </span>
                        <span className="min-w-0 flex-1 text-muted-foreground">
                          <Kind item={item} />
                        </span>
                        {item.ok && item.name && (
                          <span className="flex flex-wrap items-center gap-2">
                            <DownloadLink name={item.name} compact />
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={pin.isPending}
                              aria-label={`${item.kept ? "Unpin" : "Keep"} the backup of ${item.at ? formatDateTimeWithZone(item.at) : item.name}`}
                              onClick={() => pin.mutate({ name: item.name as string, keep: !item.kept })}
                            >
                              {item.kept ? <PinOffIcon data-icon="inline-start" aria-hidden="true" /> : <PinIcon data-icon="inline-start" aria-hidden="true" />}
                              {item.kept ? "Unpin" : "Keep"}
                            </Button>
                            {restoreState.data?.helper && item.scope !== "organisation" && (
                              <Button type="button" variant="outline" size="sm" onClick={() => pick(item)}>
                                Restore…
                              </Button>
                            )}
                          </span>
                        )}
                        {item.ok && item.sha256 && (
                          <p className="w-full text-xs text-muted-foreground">
                            SHA-256 <span className="font-mono break-all">{item.sha256}</span>
                          </p>
                        )}
                        {!item.ok && item.detail && <p className="w-full break-words text-muted-foreground">{item.detail}</p>}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </Section>
      <div ref={restoreRef}>
        <RestoreSection state={restoreState} source={source} setSource={setSource} />
      </div>
    </>
  );
}

function RestoreSection({
  state,
  source,
  setSource,
}: {
  state: UseQueryResult<RestoreState>;
  source: Source | null;
  setSource: (source: Source | null) => void;
}) {
  const [requested, setRequested] = useState<string | null>(null);
  return (
    <Section
      id="backup-restore"
      title="Restore"
      description="Puts a backup back in place of everything Keevah holds now."
      info="On another server, the data comes back but this server keeps its own keys: saved passwords and provider keys are entered again."
    >
      {state.isPending ? (
        <Skeleton className="h-24" aria-hidden="true" />
      ) : requested || state.data?.pending ? (
        <Following requestedId={requested} />
      ) : state.isError ? (
        <ErrorState error={state.error} title="Couldn't load the restore" onRetry={() => void state.refetch()} />
      ) : !state.data.helper ? (
        <p className="max-w-[65ch] text-sm">
          This server can't restore from the dashboard: it wasn't set up with the installer. Stop Keevah and run{" "}
          <code className="font-mono text-xs">python -m scripts.restore_backup FILE --apply</code> in the Keevah folder
          (the README has the steps).
        </p>
      ) : (
        <div className="space-y-5">
          <LastRestore last={state.data.last} />
          {state.data.staged ? (
            <Confirm summary={state.data.staged} onRequested={setRequested} onDiscard={() => setSource(null)} />
          ) : (
            <Choose state={state.data} source={source} setSource={setSource} />
          )}
        </div>
      )}
    </Section>
  );
}

function LastRestore({ last }: { last: RestoreState["last"] }) {
  if (!last?.outcome) return null;
  const words = { succeeded: "Last restore worked", rolled_back: "Last restore was undone", failed: "Last restore failed" };
  const tone = last.outcome === "succeeded" ? "success" : last.outcome === "rolled_back" ? "warning" : "danger";
  return (
    <div className="space-y-1 text-sm">
      <StateWord tone={tone}>{words[last.outcome]}</StateWord>
      {last.detail && <p className="pl-3.5 break-words text-muted-foreground">{last.detail}</p>}
    </div>
  );
}

function Choose({ state, source, setSource }: { state: RestoreState; source: Source | null; setSource: (s: Source | null) => void }) {
  const queryClient = useQueryClient();
  const [progress, setProgress] = useState<number | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [key, setKey] = useState("");
  const [keyError, setKeyError] = useState<string | null>(null);

  const upload = async (file: File) => {
    setUploadError(null);
    setSource(null);
    if (file.size > state.max_upload_bytes) {
      setUploadError(`That file is larger than ${formatSize(state.max_upload_bytes)}.`);
      return;
    }
    try {
      setProgress(0);
      const { id } = await backupsApi.startUpload(file.size);
      for (let offset = 0; offset < file.size; offset += state.chunk_bytes) {
        await backupsApi.uploadChunk(id, offset, file.slice(offset, offset + state.chunk_bytes));
        setProgress(Math.min(file.size, offset + state.chunk_bytes) / file.size);
      }
      setSource({ kind: "upload", id, fileName: file.name });
    } catch (error) {
      setUploadError(errorMessage(error));
    } finally {
      setProgress(null);
    }
  };

  const check = useMutation({
    mutationFn: () =>
      backupsApi.check({
        ...(source?.kind === "upload" ? { upload_id: source.id } : { backup: source?.kind === "backup" ? source.name : "" }),
        key,
      }),
    meta: { handlesErrors: true },
    onSuccess: () => {
      setKey("");
      void queryClient.invalidateQueries({ queryKey: backupKeys.restore });
    },
    onError: (error) => setKeyError((error as ApiError).fieldErrors?.key ?? errorMessage(error)),
  });

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <p className="text-sm font-medium">1. The backup</p>
        {source ? (
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="break-all">
              {source.kind === "backup"
                ? `The backup from ${source.at ? formatDateTimeWithZone(source.at) : source.name}`
                : `Uploaded: ${source.fileName}`}
            </span>
            <Button type="button" variant="ghost" size="sm" onClick={() => setSource(null)}>
              Choose another
            </Button>
          </p>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">Press Restore… on a backup above, or upload a backup file (.age).</p>
            <label className="inline-flex">
              <span className="sr-only">Upload a backup file</span>
              <input
                type="file"
                accept=".age"
                disabled={progress !== null}
                className="text-sm file:mr-3 file:h-8 file:rounded-lg file:border file:bg-background file:px-2.5 file:text-sm file:font-medium"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void upload(file);
                  e.target.value = "";
                }}
              />
            </label>
          </>
        )}
        <div role="status" className="text-sm">
          {progress !== null && (
            <span className="inline-flex items-center gap-2">
              <UploadIcon className="size-4" aria-hidden="true" />
              Uploading… {Math.round(progress * 100)}%
            </span>
          )}
        </div>
        {uploadError && (
          <p role="alert" className="text-sm text-destructive">
            {uploadError}
          </p>
        )}
      </div>

      {source && (
        <form
          className="space-y-3 border-t pt-4"
          onSubmit={(e) => {
            e.preventDefault();
            setKeyError(null);
            if (!key.trim().toUpperCase().startsWith("AGE-SECRET-KEY-1")) {
              setKeyError("Paste the private key; it starts with AGE-SECRET-KEY-1.");
              return;
            }
            check.mutate();
          }}
        >
          <p className="text-sm font-medium">2. Check it</p>
          <Field data-invalid={!!keyError}>
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="restore-key">Private key</FieldLabel>
              <InfoTip label="Private key" id="restore-key-desc">
                Used once to open the backup, never stored. Every file is checked before anything changes.
              </InfoTip>
            </div>
            <PasswordInput
              id="restore-key"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              className="font-mono text-sm"
              aria-invalid={!!keyError}
              aria-describedby={`restore-key-desc${keyError ? " restore-key-err" : ""}`}
            />
            <FieldError id="restore-key-err">{keyError}</FieldError>
          </Field>
          <Button type="submit" variant="outline" disabled={check.isPending}>
            {check.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {check.isPending ? "Checking…" : "Check backup"}
          </Button>
        </form>
      )}
    </div>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

function Confirm({
  summary,
  onRequested,
  onDiscard,
}: {
  summary: RestoreSummary;
  onRequested: (id: string) => void;
  onDiscard: () => void;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [password, setPassword] = useState("");
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const made = summary.created_at ? formatDateTimeWithZone(summary.created_at) : "an unknown time";

  const restore = useMutation({
    mutationFn: () => backupsApi.restore(password),
    meta: { handlesErrors: true },
    onSuccess: ({ id }) => onRequested(id),
    onError: (err) => {
      const field = (err as ApiError).fieldErrors?.current_password;
      if (field) setPasswordError(field);
      else setError(errorMessage(err));
    },
  });
  const discard = useMutation({
    mutationFn: () => backupsApi.discard(),
    onSuccess: () => {
      onDiscard();
      void queryClient.invalidateQueries({ queryKey: backupKeys.restore });
    },
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        setPasswordError(null);
        if (!password) {
          setPasswordError("Enter your password.");
          return;
        }
        void confirm({
          title: `Restore the backup from ${made}?`,
          description:
            "Keevah stops, puts this backup in place of everything it holds now, and starts again; calls in progress are cut off. The files it replaces are kept on the server, and put back if Keevah doesn't start.",
          confirmLabel: "Restore",
          destructive: true,
        }).then((ok) => ok && restore.mutate());
      }}
    >
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <StateWord tone="success">Checked</StateWord>
        <span className="text-muted-foreground">Every file matches its checksum.</span>
      </p>
      <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
        <Fact term="Made">{made}</Fact>
        <Fact term="Keevah version">{summary.app_version ?? "—"}</Fact>
        <Fact term="Edition">{summary.edition}</Fact>
        <Fact term="From">{summary.same_server ? "This server" : "Another server"}</Fact>
      </dl>
      {!summary.same_server && (
        <p className="max-w-[65ch] text-sm">
          Its data comes back, re-encrypted to this server's key. This server keeps its own settings file, and the
          backup's saved secrets stay behind: re-enter the Gemini key, phone system and email passwords and backup
          location credentials afterwards. System health lists them.
        </p>
      )}
      <CurrentPasswordField
        id="restore-password"
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        error={passwordError ?? undefined}
      />
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="destructive" disabled={restore.isPending}>
          {restore.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Restore this backup…
        </Button>
        <Button type="button" variant="outline" disabled={restore.isPending || discard.isPending} onClick={() => discard.mutate()}>
          Discard
        </Button>
      </div>
    </form>
  );
}

/** After the request: Keevah goes away and comes back. Asks every few seconds, through the gap. */
function Following({ requestedId }: { requestedId: string | null }) {
  const state = useQuery({ ...restoreStateQuery(), refetchInterval: FOLLOW_EVERY_MS, retry: false });
  const last = state.data?.last;
  const done = last?.outcome && (requestedId === null || last.id === requestedId) && !state.data?.pending;
  if (done && last?.outcome) {
    return <LastRestore last={last} />;
  }
  return (
    <p role="status" className="flex flex-wrap items-center gap-x-2 text-sm">
      <Spinner aria-hidden="true" />
      <StateWord tone="progress">Restoring…</StateWord>
      <span className="text-muted-foreground">Keevah will restart. This page carries on when it's back; you may need to sign in again.</span>
    </p>
  );
}
