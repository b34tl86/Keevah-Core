import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { cn } from "cn";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { aiModelsQuery, systemApi, systemKeys, type AiModels } from "@/features/system/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";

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
    <div className="max-w-3xl space-y-6">
      <PageHeader
        title="AI models"
        description="The Google Gemini models every organisation's calls use. A change applies from the next call; nothing restarts. The API key stays in the server's .env file."
      />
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

  const field = (name: (typeof FIELDS)[number], label: string, help: string) => (
    <Field data-invalid={!!errors[name]}>
      <FieldLabel htmlFor={`model-${name}`}>{label}</FieldLabel>
      <Input
        id={`model-${name}`}
        spellCheck={false}
        autoComplete="off"
        className="max-w-md font-mono"
        aria-invalid={!!errors[name]}
        aria-describedby={`model-${name}-help${errors[name] ? ` model-${name}-error` : ""}`}
        {...form.register(name)}
      />
      <FieldDescription id={`model-${name}-help`}>{help}</FieldDescription>
      <FieldError id={`model-${name}-error`}>{errors[name]?.message}</FieldError>
    </Field>
  );

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-6">
      <FormError message={formError} />
      <Section id="models" title="Models" description="Google retires models from time to time; when one goes, calls fail until you choose a current one here.">
        <FieldGroup className="grid gap-6">
          {field("live_model", "Voice model", "Answers calls in real time. Must be a Gemini Live model, such as gemini-3.8-live.")}
          {field("summary_model", "Summary model", "Writes each call's summary and action items after it ends.")}
          {field("summary_fallback_model", "Backup summary model", "Tried when the summary model is busy or retired. Leave empty to retry the summary model.")}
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
