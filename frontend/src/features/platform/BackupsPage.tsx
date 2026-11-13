// Settings → Platform → Backups (super admins): where backups go, the key they're sealed to, when they run, how
// many are kept and who's told; then the list of backups and restoring one. A location is saved only once it
// passes Test connection (the API tests it again when it changed). Saved passwords and keys never come back: the
// field shows "Saved" with a Change button.
import { useMutation, useQuery, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { FolderPlusIcon, HardDriveIcon, PlugZapIcon, TriangleAlertIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { StateWord } from "@/components/common/badges";
import { useConfirm } from "@/components/common/confirm";
import { PageHeader } from "@/components/common/PageHeader";
import { PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { TestResult } from "@/components/common/TestResult";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { timeZones } from "@/features/settings/settings-form";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, type ApiError } from "@/lib/errors";
import { pluralize } from "@/lib/format";
import { TONE_CLASSES } from "@/lib/status";
import {
  backupKeys,
  backupSettingsQuery,
  backupsApi,
  backupsQuery,
  systemKeys,
  type BackupLocation,
  type BackupLocationInput,
  type BackupLocationKind,
  type BackupSettings,
  type BackupSettingsUpdate,
  type LocationTestResult,
} from "@/features/system/api";
import { BackUpNowPanel } from "@/features/system/BackUpNow";
import { useBackUpNow } from "@/features/system/use-back-up-now";
import { BackupListSection } from "./BackupRestore";
import { PAGE_COLUMN } from "@/components/common/layout";
import { InfoTip } from "@/components/common/InfoTip";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const KINDS: Array<{ value: BackupLocationKind; label: string }> = [
  { value: "folder", label: "Folder" },
  { value: "smb", label: "Network share" },
  { value: "s3", label: "Cloud storage" },
];
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** The form's values: everything as typed. A secret is null while the saved one is kept. */
interface Draft {
  kind: BackupLocationKind;
  path: string;
  server: string;
  port: string;
  share: string;
  folder: string;
  username: string;
  password: string | null;
  endpoint: string;
  region: string;
  bucket: string;
  prefix: string;
  access_key_id: string;
  secret_access_key: string | null;
  age_recipient: string;
  every: "day" | "week" | "month";
  at: string;
  weekday: string;
  monthday: string;
  time_zone: string;
  keep_by: "count" | "days";
  keep_count: string;
  keep_days: string;
  notify_to: string;
  failures_only: boolean;
}

function toDraft(s: BackupSettings): Draft {
  const loc: Partial<Record<string, unknown>> = (s.location ?? { kind: "folder", path: "" }) as BackupLocation;
  const text = (key: string, fallback = "") => (typeof loc[key] === "string" ? (loc[key] as string) : fallback);
  return {
    kind: (s.location?.kind ?? "folder") as BackupLocationKind,
    path: text("path"),
    server: text("server"),
    port: typeof loc.port === "number" ? String(loc.port) : "445",
    share: text("share"),
    folder: text("folder"),
    username: text("username"),
    password: loc.has_password ? null : "",
    endpoint: text("endpoint"),
    region: text("region"),
    bucket: text("bucket"),
    prefix: text("prefix"),
    access_key_id: text("access_key_id"),
    secret_access_key: loc.has_secret_access_key ? null : "",
    age_recipient: s.age_recipient,
    every: s.schedule.every,
    at: s.schedule.at,
    weekday: String(s.schedule.weekday),
    monthday: String(s.schedule.monthday),
    time_zone: s.schedule.time_zone,
    keep_by: s.keep.by,
    keep_count: String(s.keep.count),
    keep_days: String(s.keep.days),
    notify_to: s.notify.to.join(", "),
    failures_only: s.notify.failures_only,
  };
}

function toLocation(d: Draft): BackupLocationInput {
  if (d.kind === "folder") return { kind: "folder", path: d.path.trim() };
  if (d.kind === "smb") {
    return {
      kind: "smb",
      server: d.server.trim(),
      port: Number(d.port) || 445,
      share: d.share.trim(),
      folder: d.folder.trim(),
      username: d.username.trim(),
      ...(d.password !== null ? { password: d.password } : {}),
    };
  }
  return {
    kind: "s3",
    endpoint: d.endpoint.trim(),
    region: d.region.trim(),
    bucket: d.bucket.trim(),
    prefix: d.prefix.trim(),
    access_key_id: d.access_key_id.trim(),
    ...(d.secret_access_key !== null ? { secret_access_key: d.secret_access_key } : {}),
  };
}

const emails = (text: string) =>
  text
    .split(/[\s,;]+/)
    .map((e) => e.trim())
    .filter(Boolean);

/** Field errors before anything is sent; the API checks again. */
function validate(d: Draft): Record<string, string> {
  const errors: Record<string, string> = {};
  if (d.kind === "folder" && !/^(\/|[A-Za-z]:[\\/]|\\\\)/.test(d.path.trim()))
    errors.path = "Enter the folder's full path, starting with / (or a drive letter on Windows).";
  if (d.kind === "smb") {
    if (!d.server.trim()) errors.server = "Enter the server's name or address.";
    if (!d.share.trim()) errors.share = "Enter the share's name.";
    if (!/^\d+$/.test(d.port) || Number(d.port) < 1 || Number(d.port) > 65535) errors.port = "Port must be 1 to 65535.";
  }
  if (d.kind === "s3") {
    if (!/^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$/.test(d.bucket.trim())) errors.bucket = "Enter the bucket's name (lower case).";
    if (!d.access_key_id.trim()) errors.access_key_id = "Enter the access key.";
    if (d.endpoint.trim() && !/^https?:\/\//.test(d.endpoint.trim()))
      errors.endpoint = "Start with https:// (or http:// on your own network).";
  }
  if (!d.age_recipient.trim().startsWith("age1")) errors.age_recipient = "Paste the public key; it starts with age1.";
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(d.at)) errors.at = "Enter a time such as 02:30.";
  const keep = d.keep_by === "count" ? d.keep_count : d.keep_days;
  const max = d.keep_by === "count" ? 1000 : 3650;
  if (!/^\d+$/.test(keep) || Number(keep) < 1 || Number(keep) > max) errors.keep = `Use a whole number from 1 to ${max}.`;
  const bad = emails(d.notify_to).find((e) => !EMAIL_RE.test(e));
  if (bad) errors.notify_to = `${bad} isn't an email address.`;
  return errors;
}

function toUpdate(d: Draft): BackupSettingsUpdate {
  return {
    location: toLocation(d),
    age_recipient: d.age_recipient.trim(),
    schedule: {
      every: d.every,
      at: d.at,
      weekday: Number(d.weekday),
      monthday: Number(d.monthday),
      time_zone: d.time_zone,
    },
    keep: { by: d.keep_by, count: Number(d.keep_count) || 14, days: Number(d.keep_days) || 30 },
    notify: { to: emails(d.notify_to), failures_only: d.failures_only },
  };
}

export function BackupsPage() {
  const settings = useQuery(backupSettingsQuery());
  // Opened from the update dialog's "Set up backups": the way back to the update once they're set up.
  const [params] = useSearchParams();
  const fromUpdate = params.get("then") === "update";
  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader
        title="Backups"
        description="Where Keevah keeps its encrypted backups, when it makes them, how many it keeps and who hears how they went. System health shows the last backup."
      />
      {fromUpdate && (
        <p role="status" className="rounded-lg border bg-muted/40 px-4 py-3 text-sm">
          {settings.data?.configured
            ? "Backups are set up. "
            : "Set up where backups go and the key they're encrypted to, then save. "}
          <Link to="/system#updates" className="font-medium underline underline-offset-4">
            Back to the update
          </Link>
        </p>
      )}
      {settings.isError ? (
        <ErrorState error={settings.error} title="Couldn't load the backup settings" onRetry={() => void settings.refetch()} />
      ) : settings.isPending ? (
        <Skeleton className="h-96" aria-hidden="true" />
      ) : (
        <BackupSettingsForm saved={settings.data} />
      )}
      <CopyProgress />
      <BackupListSection backUpNow={<BackUpNow />} />
    </div>
  );
}

function BackupSettingsForm({ saved }: { saved: BackupSettings }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => toDraft(saved));
  const [initial, setInitial] = useState<Draft>(() => toDraft(saved));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [movedFrom, setMovedFrom] = useState<{ location: string | null; copies: number } | null>(null);
  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  useUnsavedChangesGuard(dirty);

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft((d) => ({ ...d, [key]: value }));
    setErrors((e) => {
      const { [key as string]: _gone, ...rest } = e;
      return rest;
    });
  };

  const test = useMutation({
    mutationFn: (location: BackupLocationInput) => backupsApi.testLocation(location),
    meta: { handlesErrors: true },
  });

  const save = useMutation({
    mutationFn: (body: BackupSettingsUpdate) => backupsApi.saveSettings(body),
    meta: { handlesErrors: true },
    onSuccess: (result) => {
      queryClient.setQueryData(backupKeys.settings, result.settings);
      setDraft(toDraft(result.settings));
      setInitial(toDraft(result.settings));
      void queryClient.invalidateQueries({ queryKey: systemKeys.backups });
      void queryClient.invalidateQueries({ queryKey: backupKeys.list });
      setMovedFrom(result.moved_from && result.moved_from.copies > 0 ? result.moved_from : null);
      test.reset();
      toast.success("Backup settings saved.");
    },
    onError: (error) => {
      const fields = (error as ApiError).fieldErrors ?? {};
      if (fields.location) setFormError(fields.location);
      else if (Object.keys(fields).length) setErrors(fields);
      else setFormError(errorMessage(error));
    },
  });

  const copy = useMutation({
    mutationFn: () => backupsApi.copyPrevious(),
    meta: { handlesErrors: true },
    onSuccess: () => {
      setMovedFrom(null);
      void queryClient.invalidateQueries({ queryKey: systemKeys.backups });
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    setFormError(null);
    const found = validate(draft);
    setErrors(found);
    if (Object.keys(found).length) {
      document.getElementById(`backup-${Object.keys(found)[0]}`)?.focus();
      return;
    }
    save.mutate(toUpdate(draft));
  };

  const locationErrors = Object.keys(validate(draft)).some((k) =>
    ["path", "server", "share", "port", "bucket", "access_key_id", "endpoint"].includes(k),
  );
  const keepLabel = draft.keep_by === "count" ? "Backups to keep" : "Days to keep them";
  const testConnection = (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        variant="outline"
        disabled={test.isPending || locationErrors}
        aria-describedby="backup-test-caption"
        onClick={() => test.mutate(toLocation(draft))}
      >
        {test.isPending ? (
          <Spinner data-icon="inline-start" aria-hidden="true" />
        ) : (
          <PlugZapIcon data-icon="inline-start" aria-hidden="true" />
        )}
        {test.isPending ? "Testing…" : "Test connection"}
      </Button>
      <InfoTip label="Test connection" id="backup-test-caption">
        Writes and removes a small file, and checks there's room. Saving a new location runs it too.
      </InfoTip>
    </div>
  );

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      {saved.source === "server" && (
        <p className="text-sm text-muted-foreground">
          {saved.configured
            ? "These come from the server's .env file for now. Saving them here replaces those settings."
            : "Backups aren't set up yet. Choose where they go and paste the public key they're encrypted to."}
        </p>
      )}
      <FormError message={formError} />

      <Section id="backup-location" title="Where backups go">
        <div className="space-y-4">
          <Segmented
            name="backup-kind"
            legend="Location"
            choices={KINDS}
            value={draft.kind}
            onChange={(kind) => {
              set("kind", kind);
              test.reset();
            }}
          />
          {/* A folder is one field, so Test connection sits beside it; the other kinds have it under theirs. */}
          <LocationFields draft={draft} errors={errors} set={set} test={draft.kind === "folder" ? testConnection : undefined} />
          {draft.kind !== "folder" && <div className="border-t pt-4">{testConnection}</div>}
        </div>
        {/* The result and what to do next, with room above only once there's something to show. */}
        <div className="[&>[role=status]:has(p)]:mt-3">
          <TestResult test={test} pending="Testing the location…" failure="Test connection failed" />
        </div>
        <div className="*:mt-3">
          <FolderNextStep test={test} />
        </div>
      </Section>

      {/* Two short cards, side by side where the column is wide enough. */}
      <div className="@container">
        <div className="grid gap-6 @3xl:grid-cols-2">
          <Section
            id="backup-key"
            title="Encryption key"
            info="Backups are encrypted to this public key."
            description="Keep its private key off the server, in a password manager and on paper: it's the one thing a restore needs."
          >
            <Field data-invalid={!!errors.age_recipient}>
              <FieldLabel htmlFor="backup-age_recipient">Public key</FieldLabel>
              <Input
                id="backup-age_recipient"
                value={draft.age_recipient}
                onChange={(e) => set("age_recipient", e.target.value)}
                spellCheck={false}
                autoComplete="off"
                placeholder="age1…"
                className="font-mono text-sm"
                aria-invalid={!!errors.age_recipient}
                aria-describedby={errors.age_recipient ? "backup-age_recipient-err" : undefined}
              />
              <FieldError id="backup-age_recipient-err">{errors.age_recipient}</FieldError>
            </Field>
          </Section>

          <Section id="backup-notify" title="Who hears how it went">
            {/* The addresses and the checkbox pair up when the card is wide, and stack in half a column. */}
            <div className="@container">
              <div className="grid items-start gap-4 @lg:grid-cols-2">
                <Field data-invalid={!!errors.notify_to}>
                  <FieldLabel htmlFor="backup-notify_to">Email addresses</FieldLabel>
                  <Input
                    id="backup-notify_to"
                    value={draft.notify_to}
                    onChange={(e) => set("notify_to", e.target.value)}
                    placeholder="Every super admin"
                    autoComplete="off"
                    aria-invalid={!!errors.notify_to}
                    aria-describedby={`backup-notify-desc${errors.notify_to ? " backup-notify_to-err" : ""}`}
                  />
                  <FieldDescription id="backup-notify-desc">Separate them with commas. Empty: every super admin.</FieldDescription>
                  <FieldError id="backup-notify_to-err">{errors.notify_to}</FieldError>
                </Field>
                <div className="flex items-center gap-1 @lg:pt-7">
                  <label className="flex cursor-pointer items-center gap-2 select-none">
                    <Checkbox
                      id="backup-failures_only"
                      checked={draft.failures_only}
                      aria-describedby="backup-failures_only-desc"
                      onCheckedChange={(checked) => set("failures_only", !!checked)}
                    />
                    <span className="text-sm font-medium">Only when a backup fails</span>
                  </label>
                  <InfoTip label="Only when a backup fails" id="backup-failures_only-desc">
                    A failed backup, or a location that can't be reached or is full, also opens an outage alert.
                  </InfoTip>
                </div>
              </div>
            </div>
          </Section>
        </div>
      </div>

      <Section id="backup-schedule" title="When and how many">
        <div className="space-y-4">
          {/* When, on one line where there's room: how often, the day, the time and its zone. */}
          <div className="flex flex-wrap items-start gap-4">
            <Segmented
              name="backup-every"
              legend="Back up"
              className="w-full sm:w-auto"
              choices={[
                { value: "day", label: "Daily" },
                { value: "week", label: "Weekly" },
                { value: "month", label: "Monthly" },
              ]}
              value={draft.every}
              onChange={(every) => set("every", every)}
            />
            {draft.every === "week" && (
              <Field className="sm:w-40">
                <FieldLabel htmlFor="backup-weekday">On</FieldLabel>
                <NativeSelect id="backup-weekday" value={draft.weekday} onChange={(e) => set("weekday", e.target.value)}>
                  {WEEKDAYS.map((day, i) => (
                    <option key={day} value={i}>
                      {day}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            {draft.every === "month" && (
              <Field className="sm:w-28">
                <div className="flex items-center gap-1">
                  <FieldLabel htmlFor="backup-monthday">On day</FieldLabel>
                  <InfoTip label="On day" id="backup-monthday-desc">
                    Up to the 28th, so every month has it.
                  </InfoTip>
                </div>
                <NativeSelect
                  id="backup-monthday"
                  value={draft.monthday}
                  aria-describedby="backup-monthday-desc"
                  onChange={(e) => set("monthday", e.target.value)}
                >
                  {Array.from({ length: 28 }, (_, i) => (
                    <option key={i + 1} value={i + 1}>
                      {i + 1}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            <Field data-invalid={!!errors.at} className="sm:w-36">
              <FieldLabel htmlFor="backup-at">At</FieldLabel>
              <Input
                id="backup-at"
                type="time"
                value={draft.at}
                onChange={(e) => set("at", e.target.value)}
                aria-invalid={!!errors.at}
                aria-describedby={errors.at ? "backup-at-err" : undefined}
              />
              <FieldError id="backup-at-err">{errors.at}</FieldError>
            </Field>
            <Field className="sm:w-auto sm:min-w-56 sm:flex-1">
              <FieldLabel htmlFor="backup-time_zone">Time zone</FieldLabel>
              <NativeSelect
                id="backup-time_zone"
                value={draft.time_zone}
                onChange={(e) => set("time_zone", e.target.value)}
              >
                <option value="">The server's own time</option>
                {timeZones(draft.time_zone || undefined).map((zone) => (
                  <option key={zone} value={zone}>
                    {zone.replaceAll("_", " ")}
                  </option>
                ))}
              </NativeSelect>
            </Field>
          </div>
          {/* How many, on one line where there's room. */}
          <div className="flex flex-wrap items-start gap-4 border-t pt-4">
            <Segmented
              name="backup-keep-by"
              legend="Keep"
              className="w-full sm:w-auto"
              choices={[
                { value: "count", label: "The last few" },
                { value: "days", label: "For some days" },
              ]}
              value={draft.keep_by}
              onChange={(by) => set("keep_by", by)}
            />
            <Field data-invalid={!!errors.keep} className="sm:w-48">
              <FieldLabel htmlFor="backup-keep">{keepLabel}</FieldLabel>
              <Input
                id="backup-keep"
                inputMode="numeric"
                value={draft.keep_by === "count" ? draft.keep_count : draft.keep_days}
                onChange={(e) => set(draft.keep_by === "count" ? "keep_count" : "keep_days", e.target.value)}
                aria-invalid={!!errors.keep}
                aria-describedby={`backup-keep-desc${errors.keep ? " backup-keep-err" : ""}`}
              />
              <FieldError id="backup-keep-err">{errors.keep}</FieldError>
            </Field>
          </div>
          {/* Backups are deleted by this number, so what it removes stays in view (as Data retention's does). */}
          <p id="backup-keep-desc" className="max-w-[65ch] text-sm text-muted-foreground">
            Older ones are removed after each good backup; the one just made is always kept.
          </p>
        </div>
      </Section>

      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={!dirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Testing and saving…" : "Save backup settings"}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={!dirty || save.isPending}
          onClick={() => {
            setDraft(initial);
            setErrors({});
            setFormError(null);
            test.reset();
          }}
        >
          Cancel
        </Button>
      </div>

      {movedFrom && (
        <div role="status" className="space-y-2 rounded-xl border bg-muted/20 p-4 text-sm">
          <p>
            New backups go to the new location. {pluralize(movedFrom.copies, "backup")} stay in{" "}
            {movedFrom.location ?? "the old location"}; nothing there is deleted.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" disabled={copy.isPending} onClick={() => copy.mutate()}>
              {copy.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              Copy the existing {pluralize(movedFrom.copies, "backup")} there
            </Button>
            <Button type="button" variant="ghost" onClick={() => setMovedFrom(null)}>
              Leave them
            </Button>
          </div>
        </div>
      )}
    </form>
  );
}

type LocationTest = UseMutationResult<LocationTestResult, Error, BackupLocationInput>;

/**
 * After Test connection on a folder: Create folder when it's missing and Keevah may create it (never where a NAS
 * should be mounted), then the test runs again; or a warning on a test that passed.
 */
function FolderNextStep({ test }: { test: LocationTest }) {
  const confirm = useConfirm();
  const create = useMutation({
    mutationFn: (path: string) => backupsApi.createFolder(path),
    meta: { handlesErrors: true },
  });
  const tested = test.variables;
  const result = test.status === "success" ? test.data : undefined;
  if (!result || tested?.kind !== "folder") return null;
  const path = tested.path;
  // Only a failure from after the last test: a new test clears it.
  const createFailed = create.isError && create.submittedAt > test.submittedAt;

  const onCreate = async () => {
    const ok = await confirm({
      title: "Create the backup folder?",
      description: `Create ${path} on the Keevah server for backups? Only Keevah's service user will be able to open it.`,
      confirmLabel: "Create folder",
    });
    if (!ok) return;
    create.mutate(path, { onSuccess: () => test.mutate({ kind: "folder", path }) });
  };

  if (result.ok) {
    return result.warning ? (
      <p className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-sm", TONE_CLASSES.warning)}>
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <span className="min-w-0 break-words">{result.warning.detail}</span>
      </p>
    ) : null;
  }
  if (!result.can_create && !createFailed) return null;
  return (
    <div className="grid gap-2">
      {result.can_create && (
        <div>
          <Button type="button" size="sm" disabled={create.isPending || test.isPending} onClick={() => void onCreate()}>
            {create.isPending ? (
              <Spinner data-icon="inline-start" aria-hidden="true" />
            ) : (
              <FolderPlusIcon data-icon="inline-start" aria-hidden="true" />
            )}
            {create.isPending ? "Creating…" : "Create folder"}
          </Button>
        </div>
      )}
      {createFailed && (
        <p role="alert" className={cn("rounded-lg px-3 py-2 text-sm", TONE_CLASSES.danger)}>
          Couldn't create the folder: {errorMessage(create.error)}
        </p>
      )}
    </div>
  );
}

type SetField = <K extends keyof Draft>(key: K, value: Draft[K]) => void;

function LocationFields({
  draft,
  errors,
  set,
  test,
}: {
  draft: Draft;
  errors: Record<string, string>;
  set: SetField;
  /** Test connection, beside the folder's path. */
  test?: ReactNode;
}) {
  if (draft.kind === "folder") {
    return (
      <TextField
        name="path"
        label="Folder on this server"
        value={draft.path}
        set={set}
        error={errors.path}
        mono
        addon={test}
        placeholder="/var/backups/keevah"
        description="It must belong to the keevah user (mode 700). Not inside a home folder like /home/you: Keevah can't open those. For a NAS (NFS or SMB), mount it on the server first and pick its folder here."
        info="If it doesn't exist yet, Test connection offers to create it."
      />
    );
  }
  if (draft.kind === "smb") {
    return (
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField name="server" label="Server" value={draft.server} set={set} error={errors.server} mono placeholder="nas.local" className="sm:col-span-2" />
        <TextField name="port" label="Port" value={draft.port} set={set} error={errors.port} mono inputMode="numeric" />
        <TextField name="share" label="Share" value={draft.share} set={set} error={errors.share} mono placeholder="backups" />
        <TextField
          name="folder"
          label="Folder in the share"
          value={draft.folder}
          set={set}
          error={errors.folder}
          mono
          placeholder="keevah"
          className="sm:col-span-2"
        />
        <TextField name="username" label="Username" value={draft.username} set={set} error={errors.username} className="sm:col-span-2" />
        <SecretField name="password" label="Password" value={draft.password} set={set} className="sm:col-span-3" />
      </div>
    );
  }
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <TextField
        name="endpoint"
        label="Endpoint"
        value={draft.endpoint}
        set={set}
        error={errors.endpoint}
        mono
        placeholder="https://s3.wasabisys.com"
        description="Empty for Amazon S3. Wasabi, MinIO and others give you an address."
        className="sm:col-span-2"
      />
      <TextField name="bucket" label="Bucket" value={draft.bucket} set={set} error={errors.bucket} mono />
      <TextField name="region" label="Region" value={draft.region} set={set} error={errors.region} mono placeholder="eu-west-1" />
      <TextField name="prefix" label="Folder in the bucket" value={draft.prefix} set={set} error={errors.prefix} mono placeholder="keevah" />
      <TextField name="access_key_id" label="Access key" value={draft.access_key_id} set={set} error={errors.access_key_id} mono />
      <SecretField name="secret_access_key" label="Secret key" value={draft.secret_access_key} set={set} className="sm:col-span-2" />
    </div>
  );
}

function TextField({
  name,
  label,
  value,
  set,
  error,
  description,
  info,
  addon,
  placeholder,
  mono,
  inputMode,
  className,
}: {
  name: keyof Draft;
  label: string;
  value: string;
  set: SetField;
  error?: string;
  /** What must stay in view: what to type, and what it must be. */
  description?: string;
  /** The rest, behind a "?" beside the label. */
  info?: string;
  /** Beside the input, wrapping under it when there's no room. */
  addon?: ReactNode;
  placeholder?: string;
  mono?: boolean;
  inputMode?: "numeric";
  className?: string;
}) {
  const id = `backup-${name}`;
  const describedBy =
    [description && `${id}-desc`, info && `${id}-more`, error && `${id}-err`].filter(Boolean).join(" ") || undefined;
  const input = (
    <Input
      id={id}
      value={value}
      onChange={(e) => set(name, e.target.value as never)}
      spellCheck={false}
      autoComplete="off"
      placeholder={placeholder}
      inputMode={inputMode}
      className={cn("text-sm", mono && "font-mono", addon && "min-w-0 grow basis-64")}
      aria-invalid={!!error}
      aria-describedby={describedBy}
    />
  );
  return (
    <Field data-invalid={!!error} className={className}>
      {info ? (
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor={id}>{label}</FieldLabel>
          <InfoTip label={label} id={`${id}-more`}>
            {info}
          </InfoTip>
        </div>
      ) : (
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
      )}
      {addon ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {input}
          {addon}
        </div>
      ) : (
        input
      )}
      {description && <FieldDescription id={`${id}-desc`}>{description}</FieldDescription>}
      <FieldError id={`${id}-err`}>{error}</FieldError>
    </Field>
  );
}

/** A saved secret is never shown: "Saved" with Change, which opens an empty field (Keep saved puts it back). */
function SecretField({
  name,
  label,
  value,
  set,
  className,
}: {
  name: "password" | "secret_access_key";
  label: string;
  value: string | null;
  set: SetField;
  className?: string;
}) {
  const id = `backup-${name}`;
  const [wasSaved] = useState(value === null);
  if (value === null) {
    return (
      <div className={cn("space-y-1.5", className)}>
        <p id={`${id}-label`} className="text-sm font-medium">
          {label}
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <StateWord tone="success">Saved</StateWord>
          <Button type="button" variant="outline" size="sm" aria-describedby={`${id}-label`} onClick={() => set(name, "")}>
            Change
          </Button>
        </div>
      </div>
    );
  }
  return (
    <Field className={className}>
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
        <InfoTip label={label} id={`${id}-desc`}>
          Stored encrypted, and never shown again.
        </InfoTip>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <PasswordInput
          id={id}
          value={value}
          onChange={(e) => set(name, e.target.value)}
          autoComplete="new-password"
          className="min-w-0 flex-1 text-sm"
          aria-describedby={`${id}-desc`}
        />
        {wasSaved && (
          <Button type="button" variant="ghost" size="sm" onClick={() => set(name, null)}>
            Keep saved
          </Button>
        )}
      </div>
    </Field>
  );
}

function Segmented<T extends string>({
  name,
  legend,
  choices,
  value,
  onChange,
  className,
}: {
  name: string;
  legend: string;
  choices: Array<{ value: T; label: ReactNode }>;
  value: T;
  onChange: (value: T) => void;
  className?: string;
}) {
  const legendId = useId();
  return (
    <fieldset role="radiogroup" aria-labelledby={legendId} className={cn("min-w-0", className)}>
      <legend id={legendId} className="mb-1.5 block text-xs font-medium text-muted-foreground">
        {legend}
      </legend>
      <div className="flex w-full overflow-hidden rounded-lg border bg-card sm:w-fit">
        {choices.map((choice) => (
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

/**
 * Back up now, as on System health: the button, the dialog, and the run followed to its result. It heads the list of
 * backups, in that card; the id keeps the settings search's link to it.
 */
function BackUpNow() {
  const now = useBackUpNow();
  const about = (
    <InfoTip label="Back up now">
      A backup made now, besides the scheduled ones: of everything or one organisation, saved to the backup location,
      downloaded, or both. Give it a label, and keep it if it shouldn't be cleaned up.
    </InfoTip>
  );
  return (
    <div id="backup-now" className="scroll-mt-20">
      {now.backups.data && !now.backups.data.configured ? (
        <p className="text-sm text-muted-foreground">
          Choose where backups go and the key they're encrypted to above first. {about}
        </p>
      ) : (
        <BackUpNowPanel
          now={now}
          caption={
            <>
              One every 10 minutes, and one at a time. {about}
            </>
          }
        />
      )}
    </div>
  );
}

/** Copying the old location's backups: followed while it runs. */
function CopyProgress() {
  const status = useQuery({
    ...backupsQuery(),
    refetchInterval: (query) => (query.state.data?.copy?.state === "copying" ? 3_000 : false),
  });
  const copy = status.data?.copy;
  if (!copy) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-2 text-sm">
      <HardDriveIcon className="size-4 text-muted-foreground" aria-hidden="true" />
      {copy.state === "copying" ? (
        <StateWord tone="progress">
          Copying backups… {copy.copied} of {copy.total}
        </StateWord>
      ) : copy.state === "done" ? (
        <StateWord tone="success">Copied {pluralize(copy.copied, "backup")} to the new location</StateWord>
      ) : (
        <>
          <StateWord tone="danger">Copying stopped</StateWord>
          <span className="text-muted-foreground">{copy.detail}</span>
        </>
      )}
    </div>
  );
}
