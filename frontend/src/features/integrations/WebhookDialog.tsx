import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useCan } from "@/lib/capabilities";
import { ApiError, errorMessage } from "@/lib/errors";
import { EVENTS, integrationKeys, webhookApi, type Webhook, type WebhookEvent } from "./api";

const FIELDS = ["url", "description", "events"] as const;

const schema = z.object({
  url: z
    .string()
    .trim()
    .min(1, "Enter the address to send events to.")
    .max(2000, "Use an address of up to 2,000 characters.")
    .refine((v) => /^https?:\/\/\S+$/i.test(v), "Enter a full web address, like https://example.com/hooks/keevah."),
  description: z.string().trim().max(100, "Up to 100 characters."),
  events: z.array(z.string()).min(1, "Choose at least one event."),
  include_transcript: z.boolean(),
});
type Values = z.infer<typeof schema>;

/** Add a webhook (`webhook` null) or change one. A new one's secret is handed to `onCreated`, to show once. */
export function WebhookDialog({
  open,
  onOpenChange,
  tenantId,
  webhook,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tenantId: number;
  webhook: Webhook | null;
  onCreated: (secret: string) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        <WebhookForm
          key={webhook?.id ?? "new"}
          tenantId={tenantId}
          webhook={webhook}
          onDone={(secret) => {
            onOpenChange(false);
            if (secret) onCreated(secret);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function WebhookForm({
  tenantId,
  webhook,
  onDone,
}: {
  tenantId: number;
  webhook: Webhook | null;
  onDone: (secret: string | null) => void;
}) {
  const id = useId();
  const can = useCan();
  const readsTranscripts = can("calls.transcripts");
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      url: webhook?.url ?? "",
      description: webhook?.description ?? "",
      events: webhook?.events ?? ["call.ended"],
      include_transcript: webhook?.include_transcript ?? false,
    },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: async (values: Values) => {
      const body = { ...values, events: values.events as WebhookEvent[] };
      if (webhook) {
        await webhookApi.update(tenantId, webhook.id, body);
        return null;
      }
      return (await webhookApi.create(tenantId, body)).secret;
    },
    meta: { handlesErrors: true },
    onSuccess: (secret) => {
      toast.success(webhook ? "Webhook saved" : "Webhook added");
      void queryClient.invalidateQueries({ queryKey: integrationKeys.webhooks(tenantId) });
      onDone(secret);
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELDS));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={(event) => void onSubmit(event)} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{webhook ? "Edit webhook" : "Add webhook"}</DialogTitle>
        <DialogDescription>
          Keevah sends each event you choose to this address as it happens, signed so the other system can tell it
          came from Keevah.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <Field data-invalid={!!errors.url || undefined}>
          <FieldLabel htmlFor={`${id}-url`}>Address</FieldLabel>
          <Input
            id={`${id}-url`}
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://example.com/hooks/keevah"
            aria-invalid={!!errors.url || undefined}
            aria-describedby={errors.url ? `${id}-url-error` : `${id}-url-hint`}
            {...form.register("url")}
          />
          {errors.url ? (
            <FieldError id={`${id}-url-error`}>{errors.url.message}</FieldError>
          ) : (
            <FieldDescription id={`${id}-url-hint`}>Must start with https://. Redirects aren&apos;t followed.</FieldDescription>
          )}
        </Field>

        <Field data-invalid={!!errors.description || undefined}>
          <FieldLabel htmlFor={`${id}-description`}>Name (optional)</FieldLabel>
          <Input
            id={`${id}-description`}
            placeholder="CRM, Zapier…"
            aria-invalid={!!errors.description || undefined}
            {...form.register("description")}
          />
          {errors.description && <FieldError>{errors.description.message}</FieldError>}
        </Field>

        <FieldSet data-invalid={!!errors.events || undefined}>
          <FieldLegend variant="label">Send when</FieldLegend>
          <Controller
            control={form.control}
            name="events"
            render={({ field }) => (
              <div className="grid gap-2">
                {EVENTS.map((event) => {
                  const checkId = `${id}-event-${event.value}`;
                  const checked = field.value.includes(event.value);
                  return (
                    <div key={event.value} className="flex items-center gap-2">
                      <Checkbox
                        id={checkId}
                        checked={checked}
                        onCheckedChange={(v) =>
                          field.onChange(
                            v === true ? [...field.value, event.value] : field.value.filter((e) => e !== event.value),
                          )
                        }
                      />
                      <Label htmlFor={checkId} className="text-sm font-normal">
                        {event.label} <span className="font-mono text-xs text-muted-foreground">{event.value}</span>
                      </Label>
                    </div>
                  );
                })}
              </div>
            )}
          />
          {errors.events && <FieldError>{errors.events.message}</FieldError>}
        </FieldSet>

        <Controller
          control={form.control}
          name="include_transcript"
          render={({ field }) => (
            <div className="flex items-start gap-2">
              <Checkbox
                id={`${id}-transcript`}
                checked={field.value}
                disabled={!readsTranscripts && !field.value}
                onCheckedChange={(v) => field.onChange(v === true)}
                aria-describedby={`${id}-transcript-hint`}
              />
              <div className="grid gap-1">
                <Label htmlFor={`${id}-transcript`} className="text-sm font-normal">
                  Include transcript
                </Label>
                <p id={`${id}-transcript-hint`} className="text-xs text-muted-foreground">
                  {readsTranscripts
                    ? "Word for word what was said. Leave it off unless the other system needs it."
                    : "Only someone who can read transcripts can turn this on."}
                </p>
              </div>
            </div>
          )}
        />
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" />}
          {webhook ? "Save" : "Add webhook"}
        </Button>
      </DialogFooter>
    </form>
  );
}
