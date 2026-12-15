import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { cn } from "cn";
import { PageHeader } from "@/components/common/PageHeader";
import { PasswordInput } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { aiModelsQuery, geminiKeyQuery, helpKeyQuery, systemApi, systemKeys, type AiModels } from "@/features/system/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import { PAGE_COLUMN } from "@/components/common/layout";
import { InfoTip } from "@/components/common/InfoTip";
import { FieldRow } from "@/components/common/FieldRow";

const MODEL = /^[a-z0-9][a-z0-9.-]{1,79}$/;
const modelName = z.string().trim().regex(MODEL, "Use Google's model id: lowercase letters, digits, dots and hyphens.");
const schema = z.object({
  live_model: modelName,
  summary_model: modelName,
  summary_fallback_model: z.string().trim().refine((v) => !v || MODEL.test(v), "Use Google's model id, or leave it empty."),
});
type Values = z.infer<typeof schema>;
const FIELDS = ["live_model", "summary_model", "summary_fallback_model"] as const;
const toValues = (m: AiModels): Values => ({ ...m, summary_fallback_model: m.summary_fallback_model ?? "" });

export function AiModelsPage() {
  const models = useQuery(aiModelsQuery());
  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader
        title="AI models"
        description="The Google Gemini key and models every organisation's calls use. A change applies from the next call; nothing restarts."
      />
      <GeminiKeySection />
      <HelpKeySection />
      {models.isError ? (
        <ErrorState error={models.error} title="Couldn't load the models" onRetry={() => void models.refetch()} />
      ) : models.isPending ? (
        <Skeleton className="h-80" aria-hidden="true" />
      ) : (
        <ModelsForm saved={models.data} />
      )}
    </div>
  );
}

const API_KEY = /^[A-Za-z0-9._-]{20,200}$/;
const keySchema = z.object({
  api_key: z.string().trim().regex(API_KEY, "That doesn't look like an API key: letters, digits, - and _, with no spaces."),
});
type KeyValues = z.infer<typeof keySchema>;

/** The API key: never shown, only its last four characters; a new one is checked with Google before it's saved. */
function GeminiKeySection() {
  const queryClient = useQueryClient();
  const key = useQuery(geminiKeyQuery());
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<KeyValues>({ resolver: zodResolver(keySchema), defaultValues: { api_key: "" } });
  const { errors, isDirty } = form.formState;

  const save = useMutation({
    mutationFn: (v: KeyValues) => systemApi.saveGeminiKey(v.api_key),
    meta: { handlesErrors: true },
    onSuccess: (state) => {
      queryClient.setQueryData(systemKeys.geminiKey, state);
      void queryClient.invalidateQueries({ queryKey: systemKeys.status });
      form.reset({ api_key: "" });
      toast.success("Gemini key saved. The next call uses it.");
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, ["api_key"]) : errorMessage(error));
    },
  });
  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate(v);
  });

  const current = key.data;
  const where =
    current?.source === "server"
      ? "From the server's .env file. A key saved here takes its place."
      : "Saved here, encrypted.";
  const keyLabel = current?.configured ? "New key" : "Key";
  return (
    <form onSubmit={onSubmit} noValidate>
      <Section id="api-key" title="API key" description="Make one at aistudio.google.com/apikey, with access to the Live voice models.">
        {key.isError ? (
          <ErrorState error={key.error} title="Couldn't load the key" onRetry={() => void key.refetch()} />
        ) : (
          <div className="space-y-4">
            <p className="text-sm" role="status">
              {key.isPending ? (
                "Loading…"
              ) : current?.configured ? (
                <>
                  In use: the key ending <span className="font-mono">{current.last4}</span>. {where}
                </>
              ) : (
                <span className="text-destructive">No key yet: calls go straight to a person until there is one.</span>
              )}
            </p>
            <FormError message={formError} />
            <Field data-invalid={!!errors.api_key}>
              <div className="flex items-center gap-1">
                <FieldLabel htmlFor="gemini-api-key">{keyLabel}</FieldLabel>
                <InfoTip label={keyLabel} id="gemini-api-key-help">
                  Checked with Google first; a key Google refuses isn&apos;t saved.
                </InfoTip>
              </div>
              <div className="max-w-md">
                <PasswordInput
                  id="gemini-api-key"
                  autoComplete="off"
                  spellCheck={false}
                  className="font-mono"
                  aria-invalid={!!errors.api_key}
                  aria-describedby={`gemini-api-key-help${errors.api_key ? " gemini-api-key-error" : ""}`}
                  {...form.register("api_key")}
                />
              </div>
              <FieldError id="gemini-api-key-error">{errors.api_key?.message}</FieldError>
            </Field>
            <Button type="submit" disabled={!isDirty || save.isPending}>
              {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {save.isPending ? "Checking with Google…" : "Save key"}
            </Button>
          </div>
        )}
      </Section>
    </form>
  );
}

/** Ask for help's own key, so its questions don't use up the quota calls depend on. Optional. */
function HelpKeySection() {
  const queryClient = useQueryClient();
  const key = useQuery(helpKeyQuery());
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<KeyValues>({ resolver: zodResolver(keySchema), defaultValues: { api_key: "" } });
  const { errors, isDirty } = form.formState;

  const save = useMutation({
    mutationFn: (v: KeyValues) => systemApi.saveHelpKey(v.api_key),
    meta: { handlesErrors: true },
    onSuccess: (state) => {
      queryClient.setQueryData(systemKeys.helpKey, state);
      form.reset({ api_key: "" });
      toast.success("Ask for help key saved.");
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, ["api_key"]) : errorMessage(error));
    },
  });
  const remove = useMutation({
    mutationFn: systemApi.removeHelpKey,
    meta: { handlesErrors: true },
    onSuccess: (state) => {
      queryClient.setQueryData(systemKeys.helpKey, state);
      toast.success("Ask for help key removed.");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });
  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate(v);
  });

  const current = key.data;
  const keyLabel = current?.configured ? "New help key" : "Help key";
  return (
    <form onSubmit={onSubmit} noValidate>
      <Section
        id="help-key"
        title="Ask for help key (optional)"
        description="A separate key, so help questions don't use up the limit your calls depend on."
      >
        {key.isError ? (
          <ErrorState error={key.error} title="Couldn't load the key" onRetry={() => void key.refetch()} />
        ) : (
          <div className="space-y-4">
            <p className="text-sm">
              {key.isPending ? (
                "Loading…"
              ) : current?.configured ? (
                <>
                  Ask for help uses the key ending <span className="font-mono">{current.last4}</span>.
                </>
              ) : (
                "Not set: Ask for help uses the API key above."
              )}
            </p>
            <FormError message={formError} />
            <Field data-invalid={!!errors.api_key}>
              <FieldLabel htmlFor="help-api-key">{keyLabel}</FieldLabel>
              <div className="max-w-md">
                <PasswordInput
                  id="help-api-key"
                  autoComplete="off"
                  spellCheck={false}
                  className="font-mono"
                  aria-invalid={!!errors.api_key}
                  aria-describedby={errors.api_key ? "help-api-key-error" : undefined}
                  {...form.register("api_key")}
                />
              </div>
              <FieldError id="help-api-key-error">{errors.api_key?.message}</FieldError>
            </Field>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={!isDirty || save.isPending}>
                {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                {save.isPending ? "Checking with Google…" : "Save help key"}
              </Button>
              {current?.configured && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={remove.isPending}
                  onClick={() => {
                    setFormError(null);
                    remove.mutate();
                  }}
                >
                  Remove help key
                </Button>
              )}
            </div>
          </div>
        )}
      </Section>
    </form>
  );
}

function ModelsForm({ saved }: { saved: AiModels }) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(saved) });
  const { errors, isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  useEffect(() => form.reset(toValues(saved)), [form, saved]);

  const save = useMutation({
    mutationFn: systemApi.saveAiModels,
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(systemKeys.aiModels, updated);
      void queryClient.invalidateQueries({ queryKey: systemKeys.status });
      form.reset(toValues(updated));
      check.reset();
      toast.success("AI models saved. The next call uses them.");
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, FIELDS) : errorMessage(error));
    },
  });
  const check = useMutation({ mutationFn: () => systemApi.runCheck("gemini"), meta: { handlesErrors: true } });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate({ live_model: v.live_model, summary_model: v.summary_model, summary_fallback_model: v.summary_fallback_model || null });
  });

  /** `about` sits behind the label's "?"; `help`, what to type, stays under the box. */
  const field = (name: (typeof FIELDS)[number], label: string, about: string, help?: string) => (
    <Field data-invalid={!!errors[name]}>
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor={`model-${name}`}>{label}</FieldLabel>
        <InfoTip label={label} id={`model-${name}-more`}>
          {about}
        </InfoTip>
      </div>
      <Input
        id={`model-${name}`}
        spellCheck={false}
        autoComplete="off"
        className="max-w-md font-mono"
        aria-invalid={!!errors[name]}
        aria-describedby={[help && `model-${name}-help`, `model-${name}-more`, errors[name] && `model-${name}-error`]
          .filter(Boolean)
          .join(" ")}
        {...form.register(name)}
      />
      {help && <FieldDescription id={`model-${name}-help`}>{help}</FieldDescription>}
      <FieldError id={`model-${name}-error`}>{errors[name]?.message}</FieldError>
    </Field>
  );

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      <FormError message={formError} />
      <Section id="models" title="Models" info="Google retires models from time to time; when one goes, calls fail until you choose a current one here.">
        <FieldGroup className="grid gap-6">
          {field("live_model", "Voice model", "Answers calls in real time.", "Must be a Gemini Live model, such as gemini-3.8-live.")}
          <FieldRow>
            {field("summary_model", "Summary model", "Writes each call's summary and action items after it ends.")}
            {field("summary_fallback_model", "Backup summary model", "Tried when the summary model is busy or retired.", "Leave empty to retry the summary model.")}
          </FieldRow>
        </FieldGroup>
        <div className="mt-6 grid gap-3 border-t pt-4">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <Button type="button" variant="outline" size="sm" disabled={isDirty || check.isPending} onClick={() => check.mutate()}>
              {check.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              {check.isPending ? "Checking…" : "Check these models"}
            </Button>
            <p className="text-xs text-muted-foreground">
              {isDirty ? "Save first; the check uses the saved models." : "Asks Google whether each model exists for your API key."}
            </p>
          </div>
          <div role="status">
            {check.data && (
              <ul className="space-y-1.5 text-sm">
                {check.data.checks.map((c) => (
                  <li key={c.name} className="flex items-center gap-2">
                    <span
                      aria-hidden="true"
                      className={cn("size-2 rounded-full", c.status === "ok" ? "bg-tone-success-fg" : "bg-tone-danger-fg")}
                    />
                    <span className="font-medium">{c.label}:</span>
                    <span className="text-muted-foreground">{c.detail}</span>
                  </li>
                ))}
              </ul>
            )}
            {check.isError && <p className="text-sm text-destructive">Couldn't run the check: {errorMessage(check.error)}</p>}
          </div>
        </div>
      </Section>
      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save"}
        </Button>
        <Button type="button" variant="outline" disabled={!isDirty || save.isPending} onClick={() => form.reset(toValues(saved))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
