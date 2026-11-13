// The parts of Waiting audio that act at once, outside the settings form: uploads (with the rights confirmation), and
// a test call that rings an extension and plays the saved waiting audio.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PhoneCallIcon, Trash2Icon, UploadIcon } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import type { UseFormReturn } from "react-hook-form";
import { toast } from "sonner";
import { cn } from "cn";
import { useConfirm } from "@/components/common/confirm";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { FieldDescription, FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import type { Tenant, TestCall, WaitingAudio, WaitingFile } from "@/types/api";
import type { SettingsValues } from "../settings-form";
import { lengthOf, waitingApi, waitingAudioQuery, waitingKeys, waitingTestQuery } from "./api";
import { PlayerProblem, PreviewButton } from "./parts";
import { useAudioPlayer } from "./use-audio-player";
import { PAGE_COLUMN } from "@/components/common/layout";
import { FieldRow } from "@/components/common/FieldRow";
import { InfoTip } from "@/components/common/InfoTip";

const LABELS: Record<string, string> = { mp3: "MP3", wav: "WAV", m4a: "M4A", ogg: "OGG" };
const ACCEPT = ".mp3,.wav,.m4a,.ogg,audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/ogg";
const ACTIVE: TestCall["status"][] = ["checking", "ringing", "answered", "talking"];

export function WaitingAudioTools({
  tenant,
  form,
  dirty,
}: {
  tenant: Tenant;
  form: UseFormReturn<SettingsValues>;
  /** Unsaved changes: the test call plays what's saved. */
  dirty: boolean;
}) {
  const audio = useQuery(waitingAudioQuery(tenant.id));
  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <Uploads tenant={tenant} form={form} audio={audio.data} />
      <WaitingTestCall tenant={tenant} dirty={dirty} />
    </div>
  );
}

function Uploads({
  tenant,
  form,
  audio,
}: {
  tenant: Tenant;
  form: UseFormReturn<SettingsValues>;
  audio: WaitingAudio | undefined;
}) {
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const player = useAudioPlayer();
  const id = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<"music" | "message">("music");
  const [rights, setRights] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const formats = (audio?.formats ?? ["wav"]).map((f) => LABELS[f] ?? f.toUpperCase());
  const maxMb = Math.round((audio?.max_bytes ?? 20 * 1024 * 1024) / (1024 * 1024));

  const upload = useMutation({
    mutationFn: () => waitingApi.upload(tenant.id, file!, kind),
    meta: { handlesErrors: true },
    onSuccess: (added) => {
      void queryClient.invalidateQueries({ queryKey: waitingKeys.all(tenant.id) });
      toast.success(`${added.name} is ready.`);
      // Your own audio, with nothing chosen yet: this is it.
      if (added.kind === "music" && form.getValues("waiting_source") === "custom" && !form.getValues("waiting_file")) {
        form.setValue("waiting_file", String(added.id), { shouldDirty: true });
        form.clearErrors("waiting_file");
      }
      setFile(null);
      setRights(false);
      if (fileRef.current) fileRef.current.value = "";
    },
    onError: (error) => setProblem(isStatus(error, 429) ? "Too many uploads. Try again later." : errorMessage(error)),
  });

  const remove = useMutation({
    mutationFn: (target: WaitingFile) => waitingApi.remove(tenant.id, target.id),
    meta: { handlesErrors: true },
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: waitingKeys.all(tenant.id) }),
    onError: (error) => setProblem(errorMessage(error)),
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setProblem(null);
    if (!file) {
      setFileError("Choose a file to upload.");
      fileRef.current?.focus();
      return;
    }
    if (file.size > (audio?.max_bytes ?? Infinity)) {
      setFileError(`Files can be up to ${maxMb} MB.`);
      fileRef.current?.focus();
      return;
    }
    if (!rights) return; // the button says why
    upload.mutate();
  };

  const askRemove = async (target: WaitingFile) => {
    const ok = await confirm({
      title: `Delete ${target.name}?`,
      description: "It's removed from this server for good. Upload it again to use it later.",
      confirmLabel: "Delete",
      destructive: true,
    });
    if (ok) remove.mutate(target);
  };

  const files = audio?.files ?? [];
  return (
    <Card id="waiting-uploads" role="region" aria-labelledby={`${id}-title`} className="scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-1">
          <h2 id={`${id}-title`}>Uploads</h2>
          <InfoTip label="Uploads">
            Music to play while callers wait, or a recorded message. Keevah converts each file for phone lines: one
            channel, the volume evened out and the silence at either end trimmed.
          </InfoTip>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        {/* Its own form: uploading never saves (or submits) the settings around it. */}
        <form onSubmit={submit} noValidate className="grid gap-4" aria-label="Upload waiting audio">
          <FieldRow>
            <div className="grid min-w-0 gap-1.5">
              <label htmlFor={`${id}-file`} className="text-sm font-medium">
                File
              </label>
              <input
                ref={fileRef}
                id={`${id}-file`}
                type="file"
                accept={ACCEPT}
                aria-invalid={!!fileError}
                aria-describedby={[`${id}-file-limits`, fileError && `${id}-file-error`].filter(Boolean).join(" ")}
                className="block w-full min-w-0 text-sm file:mr-3 file:rounded-md file:border file:bg-card file:px-3 file:py-1.5 file:text-sm file:font-medium"
                onChange={(event) => {
                  setFile(event.target.files?.[0] ?? null);
                  setFileError(null);
                  setProblem(null);
                }}
              />
              <FieldDescription id={`${id}-file-limits`}>
                {formats.join(", ")}; up to {maxMb} MB and {Math.round((audio?.max_seconds ?? 600) / 60)} minutes.
              </FieldDescription>
              <FieldError id={`${id}-file-error`}>{fileError}</FieldError>
              {!audio?.formats.includes("mp3") && audio && (
                <FieldDescription>
                  This server converts WAV files only. To upload MP3, M4A or OGG, the operator installs ffmpeg.
                </FieldDescription>
              )}
            </div>
            <fieldset className="grid min-w-0 gap-1">
              <legend className="mb-1 text-sm font-medium">It&apos;s</legend>
              {(["music", "message"] as const).map((value) => (
                <label key={value} className="flex min-h-11 cursor-pointer items-center gap-3 text-sm sm:min-h-8">
                  <input
                    type="radio"
                    name={`${id}-kind`}
                    value={value}
                    checked={kind === value}
                    onChange={() => setKind(value)}
                    className="size-4 shrink-0 accent-primary"
                  />
                  {value === "music" ? "Music, to play on a loop" : "A message, to play between the music (up to a minute)"}
                </label>
              ))}
            </fieldset>
          </FieldRow>
          {/* The rights confirmation, then the button it unlocks, on one line where there's room. */}
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            <div className="flex items-start gap-3">
              <Checkbox
                id={`${id}-rights`}
                className="mt-0.5"
                checked={rights}
                onCheckedChange={(checked) => setRights(checked === true)}
              />
              <label htmlFor={`${id}-rights`} className="cursor-pointer text-sm">
                I have the rights to use this audio on calls
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="submit"
                aria-disabled={!rights || upload.isPending}
                aria-describedby={!rights ? `${id}-rights-needed` : undefined}
                className="aria-disabled:opacity-50"
                onClick={(event) => {
                  if (!rights || upload.isPending) event.preventDefault();
                }}
              >
                {upload.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : <UploadIcon data-icon="inline-start" aria-hidden="true" />}
                {upload.isPending ? "Converting…" : "Upload"}
              </Button>
              {!rights && (
                <p id={`${id}-rights-needed`} className="text-xs text-muted-foreground">
                  Tick the rights confirmation to upload.
                </p>
              )}
            </div>
          </div>
          <div role="status" className="empty:hidden">
            {problem && <p className="text-sm text-destructive">{problem}</p>}
          </div>
        </form>

        {files.length > 0 ? (
          <ul className="divide-y rounded-lg border" aria-label="Uploaded audio">
            {files.map((f) => (
              <li key={f.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{f.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {f.kind === "music" ? "Music" : "Message"} · <span className="tabular-nums">{lengthOf(f)}</span>
                    {f.in_use && " · In use"}
                  </p>
                </div>
                <PreviewButton player={player} id={`upload-${f.id}`} name={f.name} load={() => waitingApi.fileAudio(tenant.id, f.id)} />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className={cn("text-muted-foreground", !f.in_use && "hover:text-destructive")}
                  aria-label={`Delete ${f.name}`}
                  aria-disabled={f.in_use}
                  aria-describedby={f.in_use ? `${id}-in-use` : undefined}
                  onClick={() => {
                    if (!f.in_use) void askRemove(f);
                  }}
                >
                  <Trash2Icon aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Nothing uploaded yet.</p>
        )}
        {files.some((f) => f.in_use) && (
          <p id={`${id}-in-use`} className="text-xs text-muted-foreground">
            An upload in use can&apos;t be deleted: choose something else for it and save first.
          </p>
        )}
        <PlayerProblem player={player} />
      </CardContent>
    </Card>
  );
}

function WaitingTestCall({ tenant, dirty }: { tenant: Tenant; dirty: boolean }) {
  const queryClient = useQueryClient();
  const id = useId();
  const [target, setTarget] = useState("");
  const [department, setDepartment] = useState("");
  const [testId, setTestId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const departments = Object.keys(tenant.department_extensions ?? {});
  const test = useQuery({
    ...waitingTestQuery(tenant.id, testId ?? 0),
    enabled: testId !== null,
    refetchInterval: (query) => (query.state.data && !ACTIVE.includes(query.state.data.status) ? false : 2000),
  });
  const ring = useMutation({
    mutationFn: () => waitingApi.testCall(tenant.id, target.replace(/[\s\-().]/g, ""), department || null),
    meta: { handlesErrors: true },
    onSuccess: (started) => {
      setTestId(started.id);
      queryClient.setQueryData(waitingKeys.test(tenant.id, started.id), started);
    },
    onError: (failure) => setError(errorMessage(failure)),
  });
  const running = !!test.data && ACTIVE.includes(test.data.status);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!/^\+?[0-9]{2,20}$/.test(target.replace(/[\s\-().]/g, ""))) {
      setError("Enter the extension to ring, like 201.");
      return;
    }
    if (!running) ring.mutate();
  };

  const status = test.data && describe(test.data);
  return (
    <Card id="waiting-test" role="region" aria-labelledby={`${id}-title`} className="scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-1">
          <h2 id={`${id}-title`}>Test call</h2>
          <InfoTip label="Test call">
            Keevah rings an extension through your phone line and plays the saved waiting audio, with a message if
            there is one, then hangs up.
          </InfoTip>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} noValidate className="grid gap-4" aria-label="Test the waiting audio">
          {/* The two fields and Ring on one line where there's room. */}
          <div className="grid gap-x-4 gap-y-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] lg:items-end">
            <div className="grid gap-1.5">
              <label htmlFor={`${id}-target`} className="text-sm font-medium">
                Extension to ring
              </label>
              <Input
                id={`${id}-target`}
                inputMode="tel"
                autoComplete="off"
                placeholder="201"
                value={target}
                aria-invalid={!!error}
                aria-describedby={error ? `${id}-error` : undefined}
                onChange={(event) => {
                  setTarget(event.target.value);
                  setError(null);
                }}
              />
            </div>
            <div className="grid gap-1.5">
              <label htmlFor={`${id}-department`} className="text-sm font-medium">
                Play
              </label>
              <NativeSelect id={`${id}-department`} value={department} onChange={(event) => setDepartment(event.target.value)}>
                <option value="">The organisation&apos;s waiting audio</option>
                {departments.map((name) => (
                  <option key={name} value={name}>
                    {name.replace(/_/g, " ")}&apos;s waiting audio
                  </option>
                ))}
              </NativeSelect>
            </div>
            <div>
              <Button type="submit" variant="outline" aria-disabled={running || ring.isPending} className="aria-disabled:opacity-50">
                {ring.isPending ? <Spinner data-icon="inline-start" aria-hidden="true" /> : <PhoneCallIcon data-icon="inline-start" aria-hidden="true" />}
                Ring
              </Button>
            </div>
          </div>
          <FieldError id={`${id}-error`}>{error}</FieldError>
          {dirty && <p className="text-xs text-muted-foreground">It plays what&apos;s saved: save your changes first.</p>}
          <div role="status" className="empty:hidden">
            {status && (
              <p className={cn("text-sm", status.tone === "bad" && "text-tone-warning-fg")}>
                {status.word}
                {test.data?.detail ? `: ${test.data.detail}` : ""}
              </p>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function describe(test: TestCall): { word: string; tone: "ok" | "bad" } {
  const words: Record<TestCall["status"], string> = {
    checking: "Checking the line…",
    ringing: `Ringing ${test.target}…`,
    answered: "Answered",
    talking: "Playing the waiting audio…",
    finished: "Finished",
    no_answer: "No answer",
    failed: "Couldn't place the call",
  };
  return { word: words[test.status] ?? test.status, tone: test.status === "no_answer" || test.status === "failed" ? "bad" : "ok" };
}
