import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { ME_KEY, useUser } from "@/auth/auth";
import { RoleBadge } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors, charCount } from "@/features/users/form-errors";
import { ApiError, errorMessage } from "@/lib/errors";
import { normalisePhone, PHONE_HINT, phoneField, phoneForField } from "@/lib/phone";
import type { Me } from "@/types/api";
import { accountApi, accountKeys } from "./api";
import { ChangeEmailDialog } from "./ChangeEmailDialog";

const profileSchema = z.object({
  full_name: z
    .string()
    .trim()
    .min(1, "Enter your name.")
    .refine((v) => charCount(v) <= 200, "Use 200 characters or fewer."),
  phone: phoneField,
});
type ProfileInput = z.input<typeof profileSchema>;
type ProfileValues = z.output<typeof profileSchema>;
/** DOM order, so the first server error focused is the first one on screen. */
const FIELDS = ["full_name", "phone"] as const;

const formValues = (me: Me): ProfileInput => ({ full_name: me.full_name, phone: phoneForField(me.phone) });

export function ProfileSection() {
  const me = useUser();
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  // Fixed ids so the settings search can open a field.
  const ids = { name: "profile-name", phone: "profile-phone" };
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const [emailOpen, setEmailOpen] = useState(false);
  const form = useForm<ProfileInput, unknown, ProfileValues>({
    resolver: zodResolver(profileSchema),
    mode: "onTouched",
    defaultValues: formValues(me),
  });
  const { errors, isDirty } = form.formState;

  const mutation = useMutation({
    mutationFn: (v: ProfileValues) => accountApi.updateProfile({ full_name: v.full_name, phone: normalisePhone(v.phone) }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      // The header and user menu read ["me"], whose staleTime is Infinity: put the new one there.
      queryClient.setQueryData(ME_KEY, updated);
      form.reset(formValues(updated));
      void queryClient.invalidateQueries({ queryKey: accountKeys.activity });
      toast.success("Profile saved.");
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELDS));
      } else {
        setFormError(errorMessage(error));
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <Section
      id="profile"
      title="Profile"
      info="Your name, phone and email. Ask an administrator if your role or organisation is wrong."
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        <FormError message={formError} />
        <FieldGroup>
          <div className="grid gap-5 sm:grid-cols-2">
            <Field data-invalid={!!errors.full_name}>
              <FieldLabel htmlFor={ids.name}>Name</FieldLabel>
              <Input
                id={ids.name}
                autoComplete="name"
                aria-invalid={!!errors.full_name}
                aria-describedby={errors.full_name ? `${ids.name}-error` : undefined}
                {...form.register("full_name")}
              />
              <FieldError id={`${ids.name}-error`}>{errors.full_name?.message}</FieldError>
            </Field>

            <Field data-invalid={!!errors.phone}>
              <FieldLabel htmlFor={ids.phone}>
                Phone <span className="font-normal text-muted-foreground">(optional)</span>
              </FieldLabel>
              <Input
                id={ids.phone}
                type="tel"
                autoComplete="tel"
                inputMode="tel"
                aria-invalid={!!errors.phone}
                aria-describedby={`${ids.phone}-hint${errors.phone ? ` ${ids.phone}-error` : ""}`}
                {...form.register("phone")}
              />
              <FieldDescription id={`${ids.phone}-hint`}>{PHONE_HINT}</FieldDescription>
              <FieldError id={`${ids.phone}-error`}>{errors.phone?.message}</FieldError>
            </Field>
          </div>
        </FieldGroup>
        <div>
          <Button type="submit" className={phoneButton} disabled={!isDirty || mutation.isPending}>
            {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {mutation.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      </form>

      <dl className="mt-6 grid gap-x-6 gap-y-4 border-t pt-5 text-sm sm:grid-cols-3">
        <div className="min-w-0 space-y-1 sm:col-span-3">
          <dt className="text-xs font-medium text-muted-foreground">Email</dt>
          <dd className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
            <span className="min-w-0 font-medium [overflow-wrap:anywhere]">{me.email}</span>
            <Button type="button" variant="outline" size="sm" onClick={() => setEmailOpen(true)}>
              Change email
            </Button>
          </dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs font-medium text-muted-foreground">Role</dt>
          <dd>
            <RoleBadge role={me.active?.role ?? me.role} label={me.active?.role_name ?? undefined} />
          </dd>
        </div>
        <div className="min-w-0 space-y-1">
          <dt className="text-xs font-medium text-muted-foreground">Organisation</dt>
          <dd className="font-medium break-words">{me.tenant_name ?? "All organisations"}</dd>
        </div>
      </dl>

      <ChangeEmailDialog open={emailOpen} onOpenChange={setEmailOpen} />
    </Section>
  );
}
