// Settings → Waiting audio: what callers hear while they wait for someone (a warm transfer's check, and while staff
// take the call or send it to the fallback), and the messages between it. Saved with the organisation's other
// settings; the uploads and the test call act at once, outside the form (WaitingAudioTools).
import { cn } from "cn";
import { useQuery } from "@tanstack/react-query";
import { MicIcon, Trash2Icon, TriangleAlertIcon, TypeIcon } from "lucide-react";
import { useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { Button } from "@/components/ui/button";
import { FieldDescription, FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import type { Tenant, WaitingFile, WaitingSource } from "@/types/api";
import {
  describedBy,
  MAX_WAITING_MESSAGES,
  WAITING_EVERY,
  WAITING_MESSAGE_MAX,
  WAITING_TRACKS,
  type SettingsValues,
} from "../settings-form";
import { SettingsSection } from "../SettingsSection";
import { lengthOf, waitingApi, waitingAudioQuery } from "./api";
import { PlayerProblem, PreviewButton } from "./parts";
import { useAudioPlayer, type AudioPlayer } from "./use-audio-player";
import { InfoTip } from "@/components/common/InfoTip";

const SOURCES: Array<{ value: WaitingSource; label: string; hint: string }> = [
  { value: "tone", label: "Hold tone", hint: "A soft tone every few seconds, so callers know the line is still open." },
  { value: "music", label: "Built-in music", hint: "Calm music made by Keevah for phone lines." },
  { value: "custom", label: "Your own audio", hint: "Music you upload, converted for phone lines." },
  { value: "silence", label: "Silence", hint: "Not recommended." },
];

export function WaitingAudioSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const player = useAudioPlayer();
  const audio = useQuery(waitingAudioQuery(tenant.id));
  const files = audio.data?.files ?? [];
  const source = useWatch({ control: form.control, name: "waiting_source" }) ?? "tone";

  return (
    <SettingsSection
      id="waiting-audio"
      title="Waiting audio"
      description="What callers hear while they wait: while the receptionist checks with a colleague, and while staff take the call or send it to the fallback."
    >
      <div className="space-y-8">
        <SourceChoice form={form} tenantId={tenant.id} player={player} music={files.filter((f) => f.kind === "music")} />
        {source === "silence" && (
          <p className="flex items-start gap-2 rounded-lg bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span>Callers may think they&apos;ve been cut off and hang up. Waiting messages still play.</span>
          </p>
        )}
        <Messages
          form={form}
          tenantId={tenant.id}
          player={player}
          recordings={files.filter((f) => f.kind === "message")}
          unrecorded={audio.data?.unrecorded ?? []}
        />
        <PlayerProblem player={player} />
      </div>
    </SettingsSection>
  );
}

/** The four choices as cards of native radios: one tab stop, the arrow keys move the choice. */
function SourceChoice({
  form,
  tenantId,
  player,
  music,
}: {
  form: UseFormReturn<SettingsValues>;
  tenantId: number;
  player: AudioPlayer;
  music: WaitingFile[];
}) {
  const { errors } = form.formState;
  const source = useWatch({ control: form.control, name: "waiting_source" }) ?? "tone";
  const track = useWatch({ control: form.control, name: "waiting_track" });
  const file = useWatch({ control: form.control, name: "waiting_file" });
  const choose = (next: WaitingSource) => {
    form.setValue("waiting_source", next, { shouldDirty: true });
    form.clearErrors("waiting_file");
  };

  return (
    // Two choices to a row from 640px; a chosen one that opens its list of tracks or files takes the whole row.
    <fieldset id="waiting-source" className="grid scroll-mt-24 gap-2 sm:grid-cols-2">
      <legend className="mb-2 text-sm font-medium">What callers hear</legend>
      {SOURCES.map((choice) => {
        const hintId = `waiting-source-${choice.value}-hint`;
        const chosen = source === choice.value;
        return (
          <div
            key={choice.value}
            className={cn(
              "rounded-lg border has-checked:border-primary has-checked:bg-primary/5 has-focus-visible:outline-2 has-focus-visible:outline-offset-2",
              chosen && (choice.value === "music" || choice.value === "custom") && "sm:col-span-2",
            )}
          >
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5">
              <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-start gap-3 sm:min-h-0">
                <input
                  type="radio"
                  name="waiting-source"
                  value={choice.value}
                  checked={chosen}
                  onChange={() => choose(choice.value)}
                  aria-describedby={hintId}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{choice.label}</span>
                  <span id={hintId} className="block text-xs text-muted-foreground">
                    {choice.hint}
                  </span>
                </span>
              </label>
              {choice.value === "tone" && (
                <PreviewButton
                  player={player}
                  id="tone"
                  name="the hold tone"
                  load={() => waitingApi.trackAudio(tenantId, "tone")}
                />
              )}
            </div>
            {chosen && choice.value === "music" && (
              <fieldset className="grid gap-1 border-t px-3 py-3">
                <legend className="sr-only">Track</legend>
                {WAITING_TRACKS.map((t) => (
                  <div key={t.id} className="flex items-center justify-between gap-3">
                    <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm sm:min-h-8">
                      <input
                        type="radio"
                        name="waiting-track"
                        value={t.id}
                        checked={track === t.id}
                        onChange={() => form.setValue("waiting_track", t.id, { shouldDirty: true })}
                        className="size-4 accent-primary"
                      />
                      {t.name}
                    </label>
                    <PreviewButton player={player} id={`track-${t.id}`} name={t.name} load={() => waitingApi.trackAudio(tenantId, t.id)} />
                  </div>
                ))}
              </fieldset>
            )}
            {chosen && choice.value === "custom" && (
              <div id="waiting-file" className="grid gap-1 border-t px-3 py-3">
                {music.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No music uploaded yet. Upload a file under Uploads, below.</p>
                ) : (
                  <fieldset className="grid gap-1" aria-describedby={describedBy(errors.waiting_file && "waiting-file-error")}>
                    <legend className="sr-only">Upload</legend>
                    {music.map((f) => (
                      <div key={f.id} className="flex items-center justify-between gap-3">
                        <label className="flex min-h-11 min-w-0 cursor-pointer items-center gap-3 text-sm sm:min-h-8">
                          <input
                            type="radio"
                            name="waiting-file"
                            value={f.id}
                            checked={file === String(f.id)}
                            onChange={() => {
                              form.setValue("waiting_file", String(f.id), { shouldDirty: true });
                              form.clearErrors("waiting_file");
                            }}
                            className="size-4 shrink-0 accent-primary"
                          />
                          <span className="min-w-0 truncate">{f.name}</span>
                          <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{lengthOf(f)}</span>
                        </label>
                        <PreviewButton player={player} id={`file-${f.id}`} name={f.name} load={() => waitingApi.fileAudio(tenantId, f.id)} />
                      </div>
                    ))}
                  </fieldset>
                )}
                <FieldError id="waiting-file-error">{errors.waiting_file?.message}</FieldError>
              </div>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

/** Messages between the music, in turn: typed (spoken in the receptionist's voice) or recordings. */
function Messages({
  form,
  tenantId,
  player,
  recordings,
  unrecorded,
}: {
  form: UseFormReturn<SettingsValues>;
  tenantId: number;
  player: AudioPlayer;
  recordings: WaitingFile[];
  unrecorded: string[];
}) {
  const { control, register } = form;
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "waiting_messages" });
  const rows = useWatch({ control, name: "waiting_messages" }) ?? [];
  const full = fields.length >= MAX_WAITING_MESSAGES;
  const everyError = errors.waiting_every?.message;

  return (
    <div id="waiting-messages" className="grid scroll-mt-24 gap-3">
      <div className="flex items-center gap-1">
        <h3 className="text-sm font-medium">Waiting messages</h3>
        <InfoTip label="Waiting messages" id="waiting-messages-help">
          Optional. A short message between the music every so often, such as “Thanks for waiting, we&apos;ll be with
          you shortly.” Several messages take turns. Typed ones are spoken in the receptionist&apos;s voice.
        </InfoTip>
      </div>
      {fields.length > 0 && (
        <ol className="grid gap-3">
          {fields.map((field, index) => {
            const row = rows[index];
            const rowErrors = errors.waiting_messages?.[index];
            const id = `waiting-message-${field.id}`;
            const label = `Message ${index + 1}`;
            return (
              <li key={field.id} className="grid gap-1">
                <div className="flex flex-wrap items-center gap-2">
                  {row?.kind === "recording" ? (
                    <NativeSelect
                      id={id}
                      aria-label={`${label}: recording`}
                      className="min-w-0 flex-1"
                      aria-invalid={!!rowErrors?.file}
                      aria-describedby={describedBy(rowErrors?.file && `${id}-error`)}
                      {...register(`waiting_messages.${index}.file`)}
                    >
                      <option value="">Choose a recording</option>
                      {recordings.map((f) => (
                        <option key={f.id} value={String(f.id)}>
                          {f.name} ({lengthOf(f)})
                        </option>
                      ))}
                    </NativeSelect>
                  ) : (
                    <Input
                      id={id}
                      aria-label={`${label}: words`}
                      className="min-w-0 flex-1 basis-60"
                      maxLength={WAITING_MESSAGE_MAX + 50}
                      placeholder="Thanks for waiting, we'll be with you shortly."
                      aria-invalid={!!rowErrors?.text}
                      aria-describedby={describedBy(rowErrors?.text && `${id}-error`)}
                      {...register(`waiting_messages.${index}.text`)}
                    />
                  )}
                  {row?.kind === "recording"
                    ? row.file && (
                        <PreviewButton
                          player={player}
                          id={`message-file-${row.file}`}
                          name={label}
                          load={() => waitingApi.fileAudio(tenantId, Number(row.file))}
                        />
                      )
                    : row?.text.trim() && (
                        <PreviewButton
                          player={player}
                          id={`message-text-${field.id}`}
                          name={label}
                          load={() => waitingApi.previewMessage(tenantId, row.text.trim())}
                        />
                      )}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="text-muted-foreground hover:text-destructive"
                    aria-label={`Remove ${label.toLowerCase()}`}
                    onClick={() => remove(index)}
                  >
                    <Trash2Icon aria-hidden="true" />
                  </Button>
                </div>
                <FieldError id={`${id}-error`}>{rowErrors?.text?.message ?? rowErrors?.file?.message}</FieldError>
              </li>
            );
          })}
        </ol>
      )}
      {unrecorded.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Being recorded in the receptionist&apos;s voice: until it&apos;s ready, a typed message is left out of calls.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={full}
          onClick={() =>
            append({ kind: "text", text: "", file: "" }, { focusName: `waiting_messages.${fields.length}.text` })
          }
        >
          <TypeIcon data-icon="inline-start" aria-hidden="true" />
          Add a typed message
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={full}
          onClick={() =>
            append({ kind: "recording", text: "", file: "" }, { focusName: `waiting_messages.${fields.length}.file` })
          }
        >
          <MicIcon data-icon="inline-start" aria-hidden="true" />
          Add a recording
        </Button>
        {full && <p className="text-sm text-muted-foreground">Up to {MAX_WAITING_MESSAGES} messages.</p>}
      </div>
      {fields.length > 0 && (
        <div className="grid gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="waiting-every" className="text-sm">
              Play a message every
            </label>
            <Input
              id="waiting-every"
              inputMode="numeric"
              className="w-20 tabular-nums"
              aria-invalid={!!everyError}
              aria-describedby={describedBy("waiting-every-help", everyError && "waiting-every-error")}
              {...register("waiting_every")}
            />
            <span className="text-sm text-muted-foreground">seconds</span>
          </div>
          <FieldDescription id="waiting-every-help">
            From {WAITING_EVERY[0]} to {WAITING_EVERY[1]} seconds of music between messages.
          </FieldDescription>
          <FieldError id="waiting-every-error">{everyError}</FieldError>
        </div>
      )}
    </div>
  );
}
