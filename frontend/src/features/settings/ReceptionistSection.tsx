import { useQuery } from "@tanstack/react-query";
import { PlayIcon, SquareIcon, TriangleAlertIcon } from "lucide-react";
import { useWatch, type Control, type UseFormReturn } from "react-hook-form";
import { cn } from "cn";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { Tenant } from "@/types/api";
import { NoticeField } from "./NoticeField";
import {
  charCount,
  describedBy,
  formatCount,
  PROMPT_MAX,
  type SettingsValues,
  type SupportedVoice,
} from "./settings-form";
import { SettingsSection } from "./SettingsSection";
import { VOICE_OPTIONS, voicesQuery, useVoicePreview } from "./voices";

export function ReceptionistSection({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { register } = form;
  const { errors } = form.formState;

  return (
    <SettingsSection
      id="receptionist"
      title="Voice and greeting"
      description="Who the receptionist is, what it knows, and how it sounds."
    >
      <FieldGroup>
        <Field data-invalid={!!errors.ai_persona_prompt}>
          <FieldLabel htmlFor="ai-persona">Persona &amp; instructions</FieldLabel>
          <FieldDescription id="ai-persona-description">
            Company name, greeting, tone, opening hours and FAQs. Caller-info collection and transfer rules are added
            automatically.
          </FieldDescription>
          <Textarea
            id="ai-persona"
            rows={12}
            className="field-sizing-fixed min-h-0 resize-y leading-relaxed"
            aria-invalid={!!errors.ai_persona_prompt}
            aria-describedby={describedBy(
              "ai-persona-description",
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

        <Field data-invalid={!!errors.receptionist_name} className="max-w-sm">
          <FieldLabel htmlFor="ai-receptionist-name">Receptionist name</FieldLabel>
          <Input
            id="ai-receptionist-name"
            autoComplete="off"
            placeholder="Optional, e.g. Sarah"
            aria-invalid={!!errors.receptionist_name}
            aria-describedby={describedBy(
              "ai-receptionist-name-description",
              errors.receptionist_name && "ai-receptionist-name-error",
            )}
            {...register("receptionist_name")}
          />
          <FieldDescription id="ai-receptionist-name-description">
            The receptionist introduces itself with this name ("Acme, this is Sarah speaking"). Leave empty for no
            name. It still tells callers it's an AI assistant if they ask.
          </FieldDescription>
          <FieldError id="ai-receptionist-name-error">{errors.receptionist_name?.message}</FieldError>
        </Field>

        <Field data-invalid={!!errors.ai_voice}>
          <FieldLabel id="ai-voice-label">Receptionist voice</FieldLabel>
          <FieldDescription id="ai-voice-description">
            Choose the voice the AI receptionist uses when speaking with callers. Listen to a sample before saving.
          </FieldDescription>
          <VoicePicker form={form} />
          <FieldError id="ai-voice-error">{errors.ai_voice?.message}</FieldError>
        </Field>

        <NoiseReductionField form={form} />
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
      description="Where a call goes when no department can take it."
    >
      <Field data-invalid={!!errors.ai_fallback_extension} className="max-w-xs">
        <FieldLabel htmlFor="ai-fallback">Fallback extension</FieldLabel>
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
        <FieldDescription id="ai-fallback-description">
          Used when the AI is unavailable or a department has no extension.
        </FieldDescription>
        <FieldError id="ai-fallback-error">{errors.ai_fallback_extension?.message}</FieldError>
      </Field>
      <LiveTransferField form={form} />
    </SettingsSection>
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
        aria-describedby="allow-live-transfer-description"
        onCheckedChange={(checked) => form.setValue("allow_live_transfer", checked === true, { shouldDirty: true })}
      />
      <div className="grid gap-1">
        <FieldLabel htmlFor="allow-live-transfer" className="cursor-pointer">
          Let staff send live calls to the fallback
        </FieldLabel>
        <FieldDescription id="allow-live-transfer-description">
          Owners, admins and managers get a "Send to fallback" button on each call in progress. Keeva tells the caller
          she's putting them through, and they're connected once someone answers
          {fallback ? ` extension ${fallback}` : ""}. If nobody does, Keeva takes a message.
          {!fallback && " Set a fallback extension above first."}
        </FieldDescription>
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
      <div className="grid gap-1">
        <FieldLabel htmlFor="noise-reduction" className="cursor-pointer">
          Reduce background noise on callers' audio
        </FieldLabel>
        <FieldDescription id="noise-reduction-description">
          Recommended. Steady sounds like air conditioning or a hissy line are turned down before the receptionist
          listens, so it understands callers better. Applies from the next call.
        </FieldDescription>
      </div>
    </Field>
  );
}

function VoicePicker({ form }: { form: UseFormReturn<SettingsValues> }) {
  const { data: voices = VOICE_OPTIONS } = useQuery(voicesQuery());
  const selectedVoice = useWatch({ control: form.control, name: "ai_voice" }) ?? "Aoede";
  const { playingVoice, play } = useVoicePreview();

  return (
    <div
      id="ai-voice"
      role="radiogroup"
      aria-labelledby="ai-voice-label"
      aria-describedby="ai-voice-description"
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3"
    >
      {voices.map((voice) => {
        const isSelected = selectedVoice === voice.id;
        const isPlaying = playingVoice === voice.id;

        return (
          <div
            key={voice.id}
            role="radio"
            aria-checked={isSelected}
            tabIndex={0}
            onClick={() =>
              form.setValue("ai_voice", voice.id as SupportedVoice, { shouldDirty: true, shouldValidate: true })
            }
            onKeyDown={(e) => {
              if (e.key === " " || e.key === "Enter") {
                e.preventDefault();
                form.setValue("ai_voice", voice.id as SupportedVoice, { shouldDirty: true, shouldValidate: true });
              }
            }}
            className={cn(
              "group relative flex flex-col justify-between rounded-xl border p-3.5 text-left transition-[border-color,background-color,box-shadow] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 select-none",
              isSelected
                ? "border-primary bg-primary/[0.04] shadow-xs ring-1 ring-primary/40"
                : "border-border bg-card hover:border-muted-foreground/30 hover:bg-muted/40",
            )}
          >
            <div>
              <div className="flex items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-heading text-sm font-semibold text-foreground tracking-tight">
                    {voice.name}
                  </span>
                  {voice.id === "Aoede" && (
                    <Badge variant="outline" className="text-[10px] px-1.5 py-0 font-medium text-primary border-primary/30">
                      Default
                    </Badge>
                  )}
                  <Badge variant="secondary" className="text-[10px] px-1.5 py-0 font-normal">
                    {voice.gender}
                  </Badge>
                </div>
                <div
                  className={cn(
                    "flex size-4 shrink-0 items-center justify-center rounded-full border transition-colors",
                    isSelected ? "border-primary bg-primary text-primary-foreground" : "border-muted-foreground/40",
                  )}
                  aria-hidden="true"
                >
                  {isSelected && <div className="size-1.5 rounded-full bg-background" />}
                </div>
              </div>

              <p className="mt-1.5 text-xs font-medium text-foreground/80">{voice.tone}</p>
              <p className="mt-1 text-xs text-muted-foreground leading-relaxed line-clamp-2">{voice.description}</p>
            </div>

            <Button
              type="button"
              variant={isPlaying ? "default" : "outline"}
              size="sm"
              className={cn(
                "mt-3 h-7 w-full gap-1.5 text-xs font-medium transition-colors",
                isPlaying ? "bg-primary text-primary-foreground hover:bg-primary/90" : "bg-card hover:bg-muted",
              )}
              aria-label={isPlaying ? `Stop preview for ${voice.name}` : `Listen to ${voice.name}`}
              onClick={(e) => {
                e.stopPropagation();
                play(voice.id);
              }}
            >
              {isPlaying ? (
                <>
                  <SquareIcon className="size-3 fill-current" aria-hidden="true" />
                  <span>Stop sample</span>
                </>
              ) : (
                <>
                  <PlayIcon className="size-3 fill-current" aria-hidden="true" />
                  <span>Preview voice</span>
                </>
              )}
            </Button>
          </div>
        );
      })}
    </div>
  );
}

/**
 * "{n} / 20,000". Not a live region (it would speak on every keystroke); the textarea references
 * it, so screen readers hear it on focus. Over the limit it says so in words, not just in red.
 */
function PromptCounter({ control }: { control: Control<SettingsValues> }) {
  const value = useWatch({ control, name: "ai_persona_prompt" }) ?? "";
  const count = charCount(value);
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
    </p>
  );
}
