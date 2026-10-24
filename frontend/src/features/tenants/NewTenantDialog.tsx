import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { EyeIcon, EyeOffIcon } from "lucide-react";
import { useId, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldDescription, FieldError, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { applyFieldErrors, charCount } from "@/features/users/form-errors";
import { ApiError, errorMessage } from "@/lib/errors";
import type { TenantCreate } from "@/types/api";
import { tenantApi, tenantKeys } from "./api";
import {
  DEFAULT_PERSONA,
  FIELD_ORDER,
  PROMPT_MAX,
  slugify,
  tenantSchema,
  type TenantFormInput,
  type TenantFormValues,
} from "./tenant-form";

export function NewTenantDialog({
  open,
  onOpenChange,
  onCloseAutoFocus,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCloseAutoFocus?: (event: Event) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl" onCloseAutoFocus={onCloseAutoFocus}>
        {/* Mounted only while open, so every open starts from the defaults. */}
        <NewTenantForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function NewTenantForm({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const id = useId();
  const fid = (name: string) => `${id}-${name}`;
  const [formError, setFormError] = useState<string | null>(null);
  const [showSecret, setShowSecret] = useState(false);
  // The subdomain follows the name until the user types their own (clearing it hands it back).
  const subdomainEdited = useRef(false);

  const form = useForm<TenantFormInput, unknown, TenantFormValues>({
    resolver: zodResolver(tenantSchema),
    mode: "onTouched",
    defaultValues: {
      name: "",
      subdomain: "",
      pbx_host: "",
      pbx_port: 5038,
      ami_username: "",
      ami_password: "",
      ai_fallback_extension: "0",
      ai_persona_prompt: DEFAULT_PERSONA,
    },
  });
  const { errors } = form.formState;
  const persona = useWatch({ control: form.control, name: "ai_persona_prompt" });
  const personaLength = charCount(persona);

  const mutation = useMutation({
    mutationFn: (values: TenantFormValues) => tenantApi.create(toCreateBody(values)),
    meta: { handlesErrors: true },
    onSuccess: (tenant) => {
      toast.success("Organisation created. Add its departments next.");
      void queryClient.invalidateQueries({ queryKey: tenantKeys.all });
      onDone();
      navigate(`/settings/reception?tenant_id=${tenant.id}`);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) {
        form.setError("subdomain", { type: "server", message: "That subdomain is already in use." });
        form.setFocus("subdomain");
        return;
      }
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELD_ORDER));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const nameField = form.register("name");
  const subdomainField = form.register("subdomain");

  const describe = (...parts: Array<string | false | undefined>) => parts.filter(Boolean).join(" ") || undefined;
  const errorId = (name: keyof TenantFormInput) => (errors[name] ? fid(`${name}-error`) : undefined);

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-6">
      <DialogHeader>
        <DialogTitle>New organisation</DialogTitle>
        <DialogDescription>
          Connect a customer's PBX to the AI receptionist. You'll add departments and their extensions next.
        </DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldSet>
        <FieldLegend>Organisation</FieldLegend>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field data-invalid={!!errors.name}>
            <FieldLabel htmlFor={fid("name")}>Name</FieldLabel>
            <Input
              id={fid("name")}
              autoComplete="off"
              aria-invalid={!!errors.name}
              aria-describedby={errorId("name")}
              {...nameField}
              onChange={(event) => {
                void nameField.onChange(event);
                if (subdomainEdited.current) return;
                form.setValue("subdomain", slugify(event.target.value), {
                  shouldValidate: form.getFieldState("subdomain").isTouched,
                });
              }}
            />
            <FieldError id={fid("name-error")}>{errors.name?.message}</FieldError>
          </Field>
          <Field data-invalid={!!errors.subdomain}>
            <FieldLabel htmlFor={fid("subdomain")}>Subdomain</FieldLabel>
            <Input
              id={fid("subdomain")}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-invalid={!!errors.subdomain}
              aria-describedby={describe(fid("subdomain-hint"), errorId("subdomain"))}
              {...subdomainField}
              onChange={(event) => {
                lowercaseInPlace(event.target);
                subdomainEdited.current = event.target.value !== "";
                void subdomainField.onChange(event);
              }}
            />
            <FieldDescription id={fid("subdomain-hint")}>Lowercase letters, digits and hyphens.</FieldDescription>
            <FieldError id={fid("subdomain-error")}>{errors.subdomain?.message}</FieldError>
          </Field>
        </div>
      </FieldSet>

      <FieldSet>
        <FieldLegend>PBX connection</FieldLegend>
        <FieldDescription>How the receptionist signs in to the PBX's Asterisk Manager Interface (AMI).</FieldDescription>
        <div className="grid gap-4 sm:grid-cols-6">
          <Field data-invalid={!!errors.pbx_host} className="sm:col-span-4">
            <FieldLabel htmlFor={fid("pbx_host")}>PBX host / IP</FieldLabel>
            <Input
              id={fid("pbx_host")}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              className="font-mono"
              aria-invalid={!!errors.pbx_host}
              aria-describedby={errorId("pbx_host")}
              {...form.register("pbx_host")}
            />
            <FieldError id={fid("pbx_host-error")}>{errors.pbx_host?.message}</FieldError>
          </Field>
          <Field data-invalid={!!errors.pbx_port} className="sm:col-span-2">
            <FieldLabel htmlFor={fid("pbx_port")}>AMI port</FieldLabel>
            <Input
              id={fid("pbx_port")}
              type="number"
              inputMode="numeric"
              min={1}
              max={65535}
              step={1}
              className="font-mono"
              aria-invalid={!!errors.pbx_port}
              aria-describedby={errorId("pbx_port")}
              {...form.register("pbx_port", { valueAsNumber: true })}
            />
            <FieldError id={fid("pbx_port-error")}>{errors.pbx_port?.message}</FieldError>
          </Field>
          <Field data-invalid={!!errors.ami_username} className="sm:col-span-3">
            <FieldLabel htmlFor={fid("ami_username")}>AMI username</FieldLabel>
            <Input
              id={fid("ami_username")}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-invalid={!!errors.ami_username}
              aria-describedby={errorId("ami_username")}
              {...form.register("ami_username")}
            />
            <FieldError id={fid("ami_username-error")}>{errors.ami_username?.message}</FieldError>
          </Field>
          <Field data-invalid={!!errors.ami_password} className="sm:col-span-3">
            <FieldLabel htmlFor={fid("ami_password")}>AMI password</FieldLabel>
            <div className="relative">
              <Input
                id={fid("ami_password")}
                type={showSecret ? "text" : "password"}
                autoComplete="new-password"
                spellCheck={false}
                className="pr-10"
                aria-invalid={!!errors.ami_password}
                aria-describedby={describe(fid("ami_password-hint"), errorId("ami_password"))}
                {...form.register("ami_password")}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="absolute top-1/2 right-1 -translate-y-1/2"
                aria-label={showSecret ? "Hide AMI password" : "Show AMI password"}
                aria-pressed={showSecret}
                onClick={() => setShowSecret((s) => !s)}
              >
                {showSecret ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
              </Button>
            </div>
            <FieldDescription id={fid("ami_password-hint")}>Stored encrypted.</FieldDescription>
            <FieldError id={fid("ami_password-error")}>{errors.ami_password?.message}</FieldError>
          </Field>
        </div>
      </FieldSet>

      <FieldSet>
        <FieldLegend>Receptionist</FieldLegend>
        <div className="grid gap-4">
          <Field data-invalid={!!errors.ai_fallback_extension} className="sm:max-w-xs">
            <FieldLabel htmlFor={fid("ai_fallback_extension")}>Fallback extension</FieldLabel>
            <Input
              id={fid("ai_fallback_extension")}
              inputMode="numeric"
              autoComplete="off"
              className="font-mono"
              aria-invalid={!!errors.ai_fallback_extension}
              aria-describedby={describe(fid("ai_fallback_extension-hint"), errorId("ai_fallback_extension"))}
              {...form.register("ai_fallback_extension")}
            />
            <FieldDescription id={fid("ai_fallback_extension-hint")}>
              Used when the AI is unavailable or a department has no extension.
            </FieldDescription>
            <FieldError id={fid("ai_fallback_extension-error")}>{errors.ai_fallback_extension?.message}</FieldError>
          </Field>
          <Field data-invalid={!!errors.ai_persona_prompt}>
            <FieldLabel htmlFor={fid("ai_persona_prompt")}>Persona &amp; instructions</FieldLabel>
            <Textarea
              id={fid("ai_persona_prompt")}
              rows={5}
              className="max-h-80 min-h-28"
              aria-invalid={!!errors.ai_persona_prompt}
              aria-describedby={describe(fid("ai_persona_prompt-count"), errorId("ai_persona_prompt"))}
              {...form.register("ai_persona_prompt")}
            />
            <p
              id={fid("ai_persona_prompt-count")}
              className={cn(
                "text-right text-xs tabular-nums",
                personaLength > PROMPT_MAX ? "text-destructive" : "text-muted-foreground",
              )}
            >
              <span aria-hidden="true">
                {personaLength.toLocaleString("en-GB")} / {PROMPT_MAX.toLocaleString("en-GB")}
              </span>
              <span className="sr-only">
                {personaLength.toLocaleString("en-GB")} of {PROMPT_MAX.toLocaleString("en-GB")} characters used
              </span>
            </p>
            <FieldError id={fid("ai_persona_prompt-error")}>{errors.ai_persona_prompt?.message}</FieldError>
          </Field>
        </div>
      </FieldSet>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Creating…" : "Create organisation"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Lower-cases an input's value as the user types, keeping the caret where it was. */
function lowercaseInPlace(input: HTMLInputElement) {
  const lower = input.value.toLowerCase();
  if (lower === input.value) return;
  const { selectionStart, selectionEnd } = input;
  input.value = lower;
  if (selectionStart !== null && selectionEnd !== null) input.setSelectionRange(selectionStart, selectionEnd);
}

function toCreateBody(values: TenantFormValues): TenantCreate {
  return { ...values, department_extensions: {} };
}
