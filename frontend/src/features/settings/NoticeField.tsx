import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { useSettingsHref } from "./use-settings-href";
import { PlayIcon, RotateCcwIcon, SquareIcon, TriangleAlertIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useWatch, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { aiNoticeQuery, tenantApi } from "@/features/tenants/api";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import type { AiNotice, Tenant } from "@/types/api";
import { InfoTip } from "@/components/common/InfoTip";
import {
  DEFAULT_NOTICE_TEMPLATE,
  describedBy,
  formatCount,
  isNoticeProblem,
  NOTICE_MAX,
  NOTICE_NAME_LENGTH,
  noticeLength,
  tidyName,
  usesReceptionistName,
  type SettingsValues,
} from "./settings-form";

// After a save the new wording is recorded in the background: look again for a couple of minutes, not forever.
const RECORDING_CHECK_MS = 5_000;
const RECORDING_CHECK_FOR_MS = 2 * 60_000;

/**
 * The AI notice every call opens with: whether it's on, the wording (empty is the standard one), Listen and Reset
 * to default, and what callers hear now. Turning it off is a compliance decision for the organisation: in many
 * places, disclosing that callers are speaking with an AI and that the call is recorded is a legal requirement.
 */
export function NoticeField({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const { errors } = form.formState;
  const enabled = useWatch({ control: form.control, name: "ai_notice_enabled" }) ?? true;
  const template = useWatch({ control: form.control, name: "ai_notice_template" }) ?? "";
  const organisation = useWatch({ control: form.control, name: "name" }) || tenant.name;
  const receptionistName = useWatch({ control: form.control, name: "receptionist_name" }) ?? "";

  // Each saved change (a new tenant object) opens a fresh window to see the recording become ready.
  const checkUntil = useRef(0);
  useEffect(() => {
    checkUntil.current = Date.now() + RECORDING_CHECK_FOR_MS;
  }, [tenant]);
  const notice = useQuery({
    ...aiNoticeQuery(tenant.id),
    refetchInterval: (query) =>
      query.state.data?.audio_ready === false && Date.now() < checkUntil.current ? RECORDING_CHECK_MS : false,
  });

  const needsName = usesReceptionistName(template) && !tidyName(receptionistName);
  const length = template.trim() ? noticeLength(template, organisation) : null;
  const ids = {
    description: "ai-notice-description",
    placeholders: "ai-notice-placeholders",
    count: "ai-notice-count",
    hint: "ai-notice-hint",
    error: "ai-notice-error",
  };

  const reset = () => {
    form.setValue("ai_notice_template", "", { shouldDirty: true });
    form.clearErrors("ai_notice_template");
    // The button goes away with the wording; leave focus on the (now empty) field.
    form.setFocus("ai_notice_template");
  };

  return (
    <Field data-invalid={!!errors.ai_notice_template}>
      <FieldLabel htmlFor="ai-notice">AI notice</FieldLabel>
      <FieldDescription id={ids.description}>
        It must say callers are talking to an AI and that the call is transcribed or recorded. Leave it empty for the
        standard wording.
      </FieldDescription>
      <Textarea
        id="ai-notice"
        rows={3}
        className="field-sizing-fixed min-h-0 resize-y leading-relaxed"
        placeholder={DEFAULT_NOTICE_TEMPLATE}
        disabled={!enabled}
        aria-invalid={!!errors.ai_notice_template}
        aria-describedby={describedBy(
          ids.description,
          ids.placeholders,
          length !== null && ids.count,
          needsName && ids.hint,
          errors.ai_notice_template && ids.error,
        )}
        {...form.register("ai_notice_template")}
      />
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <FieldDescription id={ids.placeholders} className="max-w-[65ch] text-xs">
          <span className="font-mono">{"{receptionist_name}"}</span> and{" "}
          <span className="font-mono">{"{organisation}"}</span> are filled in for you. A name counts as{" "}
          {NOTICE_NAME_LENGTH} characters, the longest allowed, so a new name can&apos;t make the notice too long.
        </FieldDescription>
        {length !== null && <NoticeCounter id={ids.count} length={length} />}
      </div>
      {needsName && (
        <p id={ids.hint} className="flex items-start gap-2 text-sm text-tone-warning-fg">
          <span aria-hidden="true" className="mt-1.5 size-2 shrink-0 rounded-full bg-current" />
          <span>
            Set a receptionist name in <NameLink /> to use this wording.
          </span>
        </p>
      )}
      <FieldError id={ids.error}>{errors.ai_notice_template?.message}</FieldError>

      <NoticeActions form={form} tenantId={tenant.id} template={template} onReset={reset} />
      {notice.data && <HeardNow notice={notice.data} tenant={tenant} />}

      <NoticeEnabledToggle form={form} />
    </Field>
  );
}

function NoticeEnabledToggle({ form }: { form: UseFormReturn<SettingsValues> }) {
  const enabled = useWatch({ control: form.control, name: "ai_notice_enabled" }) ?? true;
  return (
    <div className="grid gap-2 rounded-md border px-3 py-2.5">
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id="ai-notice-enabled"
          className="mt-0.5"
          checked={enabled}
          aria-describedby="ai-notice-enabled-description"
          onCheckedChange={(checked) => form.setValue("ai_notice_enabled", checked === true, { shouldDirty: true })}
        />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="ai-notice-enabled" className="cursor-pointer">
            Play this notice on calls
          </FieldLabel>
          <InfoTip label="Play this notice on calls" id="ai-notice-enabled-description">
            Recommended, and on by default. Turning it off is your organisation&apos;s own compliance decision: in
            many places, telling callers they&apos;re speaking with an AI and that the call is recorded is a legal
            requirement, not just a courtesy.
          </InfoTip>
        </div>
      </Field>
      {!enabled && (
        <p className="flex items-start gap-2 text-sm text-tone-warning-fg">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>
            Calls will open straight into the receptionist, with no AI or recording disclosure. Make sure that&apos;s
            allowed where your callers are.
          </span>
        </p>
      )}
    </div>
  );
}

/** "98 / 240 characters", as spoken. Not a live region (it would speak on every key); the field points at it. */
function NoticeCounter({ id, length }: { id: string; length: number }) {
  const over = length > NOTICE_MAX;
  return (
    <p
      id={id}
      className={cn("ml-auto text-right text-xs text-muted-foreground tabular-nums", over && "font-medium text-destructive")}
    >
      {over && <TriangleAlertIcon className="mr-1 inline-block size-3.5 align-[-0.15em]" aria-hidden="true" />}
      {formatCount(length)} / {formatCount(NOTICE_MAX)} <span className="sr-only">characters</span>
      {over && <> ({formatCount(length - NOTICE_MAX)} over the limit)</>}
    </p>
  );
}

function NoticeActions({
  form,
  tenantId,
  template,
  onReset,
}: {
  form: UseFormReturn<SettingsValues>;
  tenantId: number;
  template: string;
  onReset: () => void;
}) {
  const player = useNoticePlayer();
  const [problem, setProblem] = useState<string | null>(null);
  const preview = useMutation({
    mutationFn: (wording: string | null) => tenantApi.previewNotice(tenantId, wording),
    meta: { handlesErrors: true },
  });
  const busy = preview.isPending;

  const listen = () => {
    if (busy) return;
    if (player.playing) {
      player.stop();
      return;
    }
    setProblem(null);
    if (form.formState.errors.ai_notice_template?.type === "server") form.clearErrors("ai_notice_template");
    // Made inside the click: Safari only lets sound start from something the person did.
    const context = player.prepare();
    if (!context) {
      setProblem("This browser can't play the notice.");
      return;
    }
    preview.mutate(template.trim() || null, {
      onSuccess: (bytes) =>
        void player.play(context, bytes).catch(() => {
          player.stop();
          setProblem("Couldn't play the notice. Try again.");
        }),
      onError: (error) => {
        player.stop();
        if (error instanceof ApiError && error.status === 422 && isNoticeProblem(error.message)) {
          form.setError("ai_notice_template", { type: "server", message: error.message }, { shouldFocus: true });
        } else if (isStatus(error, 429)) {
          setProblem("Too many previews. Wait a minute and try again.");
        } else {
          setProblem(errorMessage(error));
        }
      },
    });
  };

  const label = busy ? "Getting the notice…" : player.playing ? "Stop" : "Listen";
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          // Not `disabled`, which would drop keyboard focus while it works.
          aria-disabled={busy}
          className="aria-disabled:opacity-50"
          aria-describedby="ai-notice-listen-caption"
          onClick={listen}
        >
          {busy ? (
            <Spinner data-icon="inline-start" aria-hidden="true" />
          ) : player.playing ? (
            <SquareIcon data-icon="inline-start" className="fill-current" aria-hidden="true" />
          ) : (
            <PlayIcon data-icon="inline-start" className="fill-current" aria-hidden="true" />
          )}
          {label}
        </Button>
        {template.trim() && (
          <Button type="button" variant="ghost" size="sm" onClick={onReset}>
            <RotateCcwIcon data-icon="inline-start" aria-hidden="true" />
            Reset to default
          </Button>
        )}
        <p id="ai-notice-listen-caption" className="text-xs text-muted-foreground">
          Plays the wording above in the saved voice and receptionist name. Nothing is saved.
        </p>
      </div>
      <div role="status" className="empty:hidden">
        {problem ? (
          <p className="flex items-start gap-2 rounded-lg bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg">
            <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span className="min-w-0 break-words">{problem}</span>
          </p>
        ) : busy ? (
          <span className="sr-only">Getting the notice ready…</span>
        ) : player.playing ? (
          <span className="sr-only">Playing the notice.</span>
        ) : null}
      </div>
    </div>
  );
}

/** What callers hear now, from the saved settings: the words, whose wording it is, and the recording's state. */
function HeardNow({ notice, tenant }: { notice: AiNotice; tenant: Tenant }) {
  // A saved wording that needs a name, with none set, is heard as the standard wording without one.
  const saved = tenant.ai_notice_template ?? "";
  const waitingForName = usesReceptionistName(saved) && !tidyName(tenant.receptionist_name ?? "");
  const ownWording = !notice.is_default && !notice.problem && !waitingForName;
  const isEnabled = notice.enabled ?? true;
  if (!isEnabled) {
    return (
      <div className="grid gap-1.5 rounded-md border px-3 py-2.5">
        <p className="text-xs text-muted-foreground">Off: callers hear nothing before the receptionist</p>
        <p className="max-w-[65ch] text-sm text-muted-foreground">{`Would say: “${notice.text}”`}</p>
      </div>
    );
  }
  return (
    <div className="grid gap-1.5 rounded-md border px-3 py-2.5">
      <p className="text-xs text-muted-foreground">Callers hear now</p>
      <p className="max-w-[65ch] text-sm">{`“${notice.text}”`}</p>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span>{ownWording ? "Your wording" : "Standard wording"}</span>
        <span aria-hidden="true">·</span>
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={cn("size-2 rounded-full", notice.audio_ready ? "bg-tone-success-fg" : "border border-muted-foreground")}
          />
          {notice.audio_ready ? (
            <span>Recorded</span>
          ) : (
            <span>Not recorded yet: until it is, the receptionist reads it out on each call</span>
          )}
        </span>
      </p>
      {notice.problem && (
        <p className="flex items-start gap-2 text-sm text-tone-warning-fg">
          <span aria-hidden="true" className="mt-1.5 size-2 shrink-0 rounded-full bg-current" />
          Your wording isn&apos;t in use: {notice.problem} Callers hear the standard wording until you change it.
        </p>
      )}
    </div>
  );
}

/**
 * Plays the notice's WAV with Web Audio. Not an <audio> element: the page's Content-Security-Policy has no
 * media-src, so it falls back to default-src 'self', which refuses blob: and data: audio, and the preview is a POST
 * (the draft wording), so it can't be an element's same-origin src either.
 */
function useNoticePlayer() {
  const contextRef = useRef<AudioContext | null>(null);
  const [playing, setPlaying] = useState(false);

  const stop = useCallback(() => {
    const context = contextRef.current;
    contextRef.current = null;
    setPlaying(false);
    if (context && context.state !== "closed") void context.close();
  }, []);

  /** Call from the click itself. Null when the browser has no Web Audio. */
  const prepare = (): AudioContext | null => {
    stop();
    if (typeof AudioContext === "undefined") return null;
    const context = new AudioContext();
    contextRef.current = context;
    if (context.state === "suspended") void context.resume();
    return context;
  };

  const play = async (context: AudioContext, bytes: ArrayBuffer) => {
    const buffer = await context.decodeAudioData(bytes);
    if (contextRef.current !== context) return; // stopped, or played again, while it was being prepared
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    source.onended = () => {
      if (contextRef.current === context) stop();
    };
    source.start();
    setPlaying(true);
  };

  useEffect(() => stop, [stop]);
  return { playing, prepare, play, stop };
}

/** The receptionist's name is set on Voice and greeting. */
function NameLink() {
  return <Link to={`${useSettingsHref("/settings/receptionist")}#ai-receptionist-name`}>Voice and greeting</Link>;
}
