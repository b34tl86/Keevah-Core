import { useQuery } from "@tanstack/react-query";
import { PlayIcon, SquareIcon, TriangleAlertIcon } from "lucide-react";
import { useWatch, type Control, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { FieldRow } from "@/components/common/FieldRow";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import type { Tenant } from "@/types/api";
import { InstructionsInput } from "./InstructionsInput";
import { NoticeField } from "./NoticeField";
import { charCount, describedBy, formatCount, PROMPT_MAX, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { switchedOffCount } from "./switched-off";
import { DEFAULT_VOICE, VOICE_OPTIONS, voicesQuery, useVoicePreview } from "./voices";
import { InfoTip } from "@/components/common/InfoTip";

export function ReceptionistSection({ form, bento = false }: { form: UseFormReturn<SettingsValues>; bento?: boolean }) {
  const { register } = form;
  const { errors } = form.formState;

  const instructionsField = (
    <Field data-invalid={!!errors.ai_persona_prompt}>
      {!bento && <FieldLabel htmlFor="ai-persona">Persona &amp; instructions</FieldLabel>}
      {!bento && (
        <FieldDescription id="ai-persona-description">
          Company name, greeting, tone, opening hours and FAQs. Caller-info collection and transfer rules are added
          automatically. Start a line with // to switch it off: the receptionist skips it, and it stays here for
          later.
        </FieldDescription>
      )}
      <InstructionsInput
        control={form.control}
        id="ai-persona"
        aria-label={bento ? "Persona & instructions" : undefined}
        rows={5}
        // Five lines when empty, growing with what's written up to about the old 12 lines, then it scrolls.
        className="field-sizing-content min-h-[calc(5lh+1rem)] max-h-[18rem] resize-y leading-relaxed"
        aria-invalid={!!errors.ai_persona_prompt}
        aria-describedby={describedBy(
          !bento && "ai-persona-description",
          "ai-persona-count",
          errors.ai_persona_prompt && "ai-persona-error",
        )}
        {...register("ai_persona_prompt")}
      />
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <FieldError id="ai-persona-error">{errors.ai_persona_prompt?.message}</FieldError>
        <PromptCounter control={form.control} />
      </div>
    </Field>
  );

  const nameField = (
    <Field data-invalid={!!errors.receptionist_name}>
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor="ai-receptionist-name">Receptionist name</FieldLabel>
        <InfoTip label="Receptionist name" id="ai-receptionist-name-more">
          The receptionist introduces itself with this name ("Acme, this is Sarah speaking"). It still tells
          callers it's an AI assistant if they ask.
        </InfoTip>
      </div>
      <Input
        id="ai-receptionist-name"
        autoComplete="off"
        placeholder="Optional, e.g. Sarah"
        aria-invalid={!!errors.receptionist_name}
        aria-describedby={describedBy(
          "ai-receptionist-name-description",
          "ai-receptionist-name-more",
          errors.receptionist_name && "ai-receptionist-name-error",
        )}
        {...register("receptionist_name")}
      />
      <FieldDescription id="ai-receptionist-name-description">Leave empty for no name.</FieldDescription>
      <FieldError id="ai-receptionist-name-error">{errors.receptionist_name?.message}</FieldError>
    </Field>
  );

  if (bento) {
    return (
      <>
        <SettingsSection
          id="receptionist"
          title="Instructions"
          description="Company name, greeting, tone, opening hours and FAQs. Caller-info collection and transfer rules are added automatically. Start a line with // to switch it off: the receptionist skips it, and it stays here for later."
          className="xl:col-span-2"
        >
          {instructionsField}
        </SettingsSection>

        <Card id="voice-identity" role="region" aria-label="Identity & Voice" className="h-full scroll-mt-20">
          <CardHeader>
            <CardTitle>Identity &amp; Voice</CardTitle>
            <CardDescription>Who the receptionist says it is and how it sounds on the phone.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <FieldRow>
              {nameField}
              <VoicePicker form={form} />
            </FieldRow>
            <NoiseReductionField form={form} />
          </CardContent>
        </Card>

        <Card id="summaries-escalation" role="region" aria-label="Summaries & Escalation" className="h-full scroll-mt-20">
          <CardHeader>
            <CardTitle>Summaries &amp; Escalation</CardTitle>
            <CardDescription>Call summary language and how frustrated callers are handled.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <EnglishSummariesField form={form} />
            <FrustratedCallersField form={form} />
          </CardContent>
        </Card>
      </>
    );
  }

  return (
    <SettingsSection
      id="receptionist"
      title="Voice and greeting"
      description="Who the receptionist is, what it knows, and how it sounds."
    >
      <FieldGroup>
        {instructionsField}

        <FieldRow>
          {nameField}

          <VoicePicker form={form} />
        </FieldRow>

        <NoiseReductionField form={form} />

        <EnglishSummariesField form={form} />

        <FrustratedCallersField form={form} />
      </FieldGroup>
    </SettingsSection>
  );
}

/** Where a call goes when the receptionist can't place it. With the departments, since it's about routing. */
export function FallbackSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { register } = form;
  const { errors } = form.formState;
  return (
    <SettingsSection
      id="fallback"
      title="Fallback extension"
      info="Where a call goes when no department can take it."
    >
      <Field data-invalid={!!errors.ai_fallback_extension} className="[&>*:not([data-slot=field-description])]:max-w-xs">
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="ai-fallback">Fallback extension</FieldLabel>
          <InfoTip label="Fallback extension" id="ai-fallback-description">
            Used when the AI is unavailable or a department has no extension.
          </InfoTip>
        </div>
        <Input
          id="ai-fallback"
          inputMode="numeric"
          autoComplete="off"
          placeholder="100"
          className="font-mono"
          aria-invalid={!!errors.ai_fallback_extension}
          aria-describedby={describedBy("ai-fallback-description", errors.ai_fallback_extension && "ai-fallback-error")}
          {...register("ai_fallback_extension")}
        />
        <FieldError id="ai-fallback-error">{errors.ai_fallback_extension?.message}</FieldError>
      </Field>
      <PressZeroField form={form} />
      <LiveTransferField form={form} />
    </SettingsSection>
  );
}

/** A caller pressing 0 to reach a person. Off by default, so a stray key press never puts anyone through. */
function PressZeroField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "press_zero_enabled" }) ?? false;
  const fallback = (useWatch({ control: form.control, name: "ai_fallback_extension" }) ?? "").trim();
  const departments = (useWatch({ control: form.control, name: "departments" }) ?? []).filter((d) => d.name.trim());
  return (
    <div className="mt-5 space-y-4">
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id="press-zero"
          className="mt-0.5"
          checked={on}
          aria-describedby={describedBy("press-zero-description", !fallback && "press-zero-needs")}
          onCheckedChange={(checked) => form.setValue("press_zero_enabled", checked === true, { shouldDirty: true })}
        />
        <div className="grid gap-1">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="press-zero" className="cursor-pointer">
              Let callers press 0 to reach a person
            </FieldLabel>
            <InfoTip label="Let callers press 0 to reach a person" id="press-zero-description">
              When this is on, a caller who presses 0 is put through to the fallback extension
              {fallback ? ` ${fallback}` : ""}, and the receptionist can tell a stuck caller about it while the office
              is open. When it's off, pressing 0 does nothing.
            </InfoTip>
          </div>
          {!fallback && <FieldDescription id="press-zero-needs">Set a fallback extension above first.</FieldDescription>}
        </div>
      </Field>
      {on && departments.length > 0 && (
        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-sm">
          <FieldLabel htmlFor="after-hours-press-zero">Press 0 after office hours</FieldLabel>
          <NativeSelect id="after-hours-press-zero" {...form.register("after_hours_press_zero_department")}>
            <option value="">Fallback extension{fallback ? ` (${fallback})` : ""}</option>
            {departments.map((d) => (
              <option key={d.name} value={d.name.trim().toLowerCase().replace(/\s+/g, "_")}>
                {d.name.trim()} ({d.extension.trim()})
              </option>
            ))}
          </NativeSelect>
          <FieldDescription>Which extension pressing 0 rings when the office is closed.</FieldDescription>
        </Field>
      )}
    </div>
  );
}

/** Staff sending a call in progress to the fallback extension from the dashboard (issue #16). Off by default. */
function LiveTransferField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "allow_live_transfer" }) ?? false;
  const fallback = (useWatch({ control: form.control, name: "ai_fallback_extension" }) ?? "").trim();
  return (
    <Field orientation="horizontal" className="mt-5 items-start gap-3">
      <Checkbox
        id="allow-live-transfer"
        className="mt-0.5"
        checked={on}
        aria-describedby={describedBy("allow-live-transfer-description", !fallback && "allow-live-transfer-needs")}
        onCheckedChange={(checked) => form.setValue("allow_live_transfer", checked === true, { shouldDirty: true })}
      />
      <div className="grid gap-1">
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="allow-live-transfer" className="cursor-pointer">
            Let staff send live calls to the fallback
          </FieldLabel>
          <InfoTip label="Let staff send live calls to the fallback" id="allow-live-transfer-description">
          Owners, admins and managers get a "Send to fallback" button on each call in progress. Keeva tells the caller
          she's putting them through, and they're connected once someone answers
          {fallback ? ` extension ${fallback}` : ""}. If nobody does, Keeva takes a message.
          </InfoTip>
        </div>
        {!fallback && (
          <FieldDescription id="allow-live-transfer-needs">Set a fallback extension above first.</FieldDescription>
        )}
      </div>
    </Field>
  );
}

/** The words every call opens with. */
export function NoticeSection({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  return (
    <SettingsSection
      id="notice"
      title="AI notice"
      description="Every call opens with this recorded notice, before the receptionist speaks."
    >
      <NoticeField form={form} tenant={tenant} />
    </SettingsSection>
  );
}

/**
 * Notice frustrated callers (issue #42): the receptionist watches for a caller who asks for a person, repeats
 * themselves or is unhappy, flags the call on the dashboard, and offers a person or puts them through.
 */
function FrustratedCallersField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "frustration_detection" }) ?? true;
  return (
    <div className="grid gap-4">
      <Field orientation="horizontal" className="items-start gap-3">
        <Checkbox
          id="frustration-detection"
          className="mt-0.5"
          checked={on}
          aria-describedby="frustration-detection-description"
          onCheckedChange={(checked) => form.setValue("frustration_detection", checked === true, { shouldDirty: true })}
        />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="frustration-detection" className="cursor-pointer">
            Notice frustrated callers
          </FieldLabel>
          <InfoTip label="Notice frustrated callers" id="frustration-detection-description">
            Recommended. When a caller asks for a person, repeats themselves, sounds upset, or the receptionist
            can't help them, the call shows Needs attention on the dashboard and in Call logs.
          </InfoTip>
        </div>
      </Field>
      {on && (
        <Field className="sm:[&>*:not([data-slot=field-description])]:max-w-sm">
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="frustration-action">What the receptionist does then</FieldLabel>
            <InfoTip label="What the receptionist does then" id="frustration-action-description">
              To the right department if it knows which one, otherwise the fallback extension. If nobody can take the
              call, it takes an urgent message.
            </InfoTip>
          </div>
          <NativeSelect
            id="frustration-action"
            aria-describedby="frustration-action-description"
            {...form.register("frustration_action")}
          >
            <option value="offer">Offer to put them through</option>
            <option value="transfer">Put them through automatically</option>
          </NativeSelect>
        </Field>
      )}
    </div>
  );
}

function EnglishSummariesField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "english_summaries" }) ?? true;
  return (
    <Field orientation="horizontal" className="items-start gap-3">
      <Checkbox
        id="english-summaries"
        className="mt-0.5"
        checked={on}
        aria-describedby="english-summaries-description"
        onCheckedChange={(checked) => form.setValue("english_summaries", checked === true, { shouldDirty: true })}
      />
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor="english-summaries" className="cursor-pointer">
          Write call summaries in English
        </FieldLabel>
        <InfoTip label="Write call summaries in English" id="english-summaries-description">
          The transcript stays in the language the caller spoke.
        </InfoTip>
      </div>
    </Field>
  );
}

function NoiseReductionField({ form }: { form: UseFormReturn<SettingsValues> }) {
  const on = useWatch({ control: form.control, name: "noise_reduction" }) ?? true;
  return (
    <Field orientation="horizontal" className="items-start gap-3">
      <Checkbox
        id="noise-reduction"
        className="mt-0.5"
        checked={on}
        aria-describedby="noise-reduction-description"
        onCheckedChange={(checked) => form.setValue("noise_reduction", checked === true, { shouldDirty: true })}
      />
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor="noise-reduction" className="cursor-pointer">
          Reduce background noise on callers' audio
        </FieldLabel>
        <InfoTip label="Reduce background noise on callers' audio" id="noise-reduction-description">
          Recommended. Steady sounds like air conditioning or a hissy line are turned down before the receptionist
          listens, so it understands callers better. Applies from the next call.
        </InfoTip>
      </div>
    </Field>
  );
}

/**
 * A select grouped by gender, a Preview button for whichever voice is picked (before saving), and a line under it
 * naming the picked voice, its gender, style and description (#20). Callers only hear a new voice once it's saved.
 */
function VoicePicker({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { data: voices = VOICE_OPTIONS } = useQuery(voicesQuery());
  const selectedVoice = useWatch({ control: form.control, name: "ai_voice" }) ?? DEFAULT_VOICE;
  const savedVoice = form.formState.defaultValues?.ai_voice;
  const error = form.formState.errors.ai_voice;
  const { playingVoice, play } = useVoicePreview();

  const voice = voices.find((v) => v.id === selectedVoice);
  const name = voice?.name ?? selectedVoice;
  const isPlaying = playingVoice === selectedVoice;
  const genders = [...new Set(voices.map((v) => v.gender))];
  const unsaved = !!savedVoice && savedVoice !== selectedVoice;

  return (
    <Field data-invalid={!!error}>
      <FieldLabel htmlFor="ai-voice">Receptionist voice</FieldLabel>
      <div className="flex items-center gap-2">
        <NativeSelect
          id="ai-voice"
          aria-invalid={!!error}
          aria-describedby={describedBy("ai-voice-description", error && "ai-voice-error")}
          {...form.register("ai_voice")}
        >
          {genders.map((gender) => (
            <optgroup key={gender} label={gender}>
              {voices
                .filter((v) => v.gender === gender)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name} — {v.gender} · {v.tone}
                    {v.id === DEFAULT_VOICE ? " (Default)" : ""}
                  </option>
                ))}
            </optgroup>
          ))}
        </NativeSelect>
        <Button
          type="button"
          variant="outline"
          className="shrink-0 gap-1.5"
          aria-label={isPlaying ? `Stop ${name} sample` : `Preview ${name}`}
          onClick={() => play(selectedVoice)}
        >
          {isPlaying ? (
            <SquareIcon className="size-3 fill-current" aria-hidden="true" />
          ) : (
            <PlayIcon className="size-3 fill-current" aria-hidden="true" />
          )}
          {isPlaying ? "Stop" : "Preview"}
        </Button>
      </div>
      <FieldDescription id="ai-voice-description">
        {voice ? (
          <>
            <span className="font-medium text-foreground">{voice.name}</span> · {voice.gender} · {voice.tone} —{" "}
            {voice.description}
          </>
        ) : (
          name
        )}
        {unsaved && ` Callers hear ${savedVoice} until you save.`}
      </FieldDescription>
      <span className="sr-only" aria-live="polite">
        {isPlaying ? `Playing the ${name} sample.` : ""}
      </span>
      <FieldError id="ai-voice-error">{error?.message}</FieldError>
    </Field>
  );
}

/**
 * "{n} / 20,000". Not a live region (it would speak on every keystroke); the textarea references
 * it, so screen readers hear it on focus. Over the limit it says so in words, not just in red.
 */
function PromptCounter({ control }: { control: Control<SettingsValues> }) {
  const value = useWatch({ control, name: "ai_persona_prompt" }) ?? "";
  const count = charCount(value);
  const off = switchedOffCount(value);
  const over = count > PROMPT_MAX;
  return (
    <p
      id="ai-persona-count"
      className={cn(
        "ml-auto text-right text-xs text-muted-foreground tabular-nums",
        over && "font-medium text-destructive",
      )}
    >
      {over && <TriangleAlertIcon className="mr-1 inline-block size-3.5 align-[-0.15em]" aria-hidden="true" />}
      {formatCount(count)} / {formatCount(PROMPT_MAX)} <span className="sr-only">characters</span>
      {over && <> ({formatCount(count - PROMPT_MAX)} over the limit)</>}
      {off > 0 && <span className="block">{off === 1 ? "1 line switched off" : `${formatCount(off)} lines switched off`}</span>}
    </p>
  );
}
