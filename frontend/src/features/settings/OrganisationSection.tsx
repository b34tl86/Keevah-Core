import type { ChangeEvent } from "react";
import { Controller, type UseFormReturn } from "react-hook-form";
import { useConfirm } from "@/components/common/confirm";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { InfoTip } from "@/components/common/InfoTip";
import type { Tenant } from "@/types/api";
import { describedBy, type SettingsValues } from "./settings-form";
import { SettingsSection } from "./SettingsSection";

/** Lowercase as the user types, keeping the caret where it was. */
function lowercaseInPlace(event: ChangeEvent<HTMLInputElement>) {
  const input = event.target;
  const lower = input.value.toLowerCase();
  if (lower === input.value) return;
  const { selectionStart, selectionEnd } = input;
  input.value = lower;
  input.setSelectionRange(selectionStart, selectionEnd);
}

export function OrganisationSection({
  form,
  tenant,
  isSuper,
}: {
  form: UseFormReturn<SettingsValues>;
  tenant: Tenant;
  isSuper: boolean;
}) {
  return (
    <SettingsSection
      id="organisation"
      title="Organisation"
      description={isSuper ? undefined : "Contact a platform administrator to rename your organisation."}
      info={isSuper ? "Platform-level details for this organisation." : undefined}
    >
      {isSuper ? (
        <EditableOrganisation form={form} tenant={tenant} />
      ) : (
        <dl className="grid gap-4 sm:grid-cols-2">
          <div className="min-w-0 space-y-1">
            <dt className="text-sm text-muted-foreground">Organisation name</dt>
            <dd className="font-medium break-words">{tenant.name}</dd>
          </div>
          <div className="min-w-0 space-y-1">
            <dt className="text-sm text-muted-foreground">Subdomain</dt>
            <dd className="font-mono break-all">{tenant.subdomain}</dd>
          </div>
        </dl>
      )}
    </SettingsSection>
  );
}

function EditableOrganisation({ form, tenant }: { form: UseFormReturn<SettingsValues>; tenant: Tenant }) {
  const confirm = useConfirm();
  const { register, control, getValues } = form;
  const { errors } = form.formState;
  const subdomain = register("subdomain");

  return (
    <FieldGroup>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field data-invalid={!!errors.name}>
          <FieldLabel htmlFor="org-name">Organisation name</FieldLabel>
          <Input
            id="org-name"
            autoComplete="off"
            aria-invalid={!!errors.name}
            aria-describedby={describedBy(errors.name && "org-name-error")}
            {...register("name")}
          />
          <FieldError id="org-name-error">{errors.name?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.subdomain}>
          <FieldLabel htmlFor="org-subdomain">Subdomain</FieldLabel>
          <Input
            id="org-subdomain"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            className="font-mono"
            aria-invalid={!!errors.subdomain}
            aria-describedby={describedBy("org-subdomain-description", errors.subdomain && "org-subdomain-error")}
            {...subdomain}
            onChange={(event) => {
              lowercaseInPlace(event);
              return subdomain.onChange(event);
            }}
          />
          <FieldDescription id="org-subdomain-description">Lowercase letters, digits and hyphens.</FieldDescription>
          <FieldError id="org-subdomain-error">{errors.subdomain?.message}</FieldError>
        </Field>
      </div>

      <Controller
        control={control}
        name="is_active"
        render={({ field }) => (
          <Field orientation="horizontal">
            <Checkbox
              id="org-active"
              ref={field.ref}
              name={field.name}
              checked={field.value}
              onBlur={field.onBlur}
              aria-describedby="org-active-description"
              onCheckedChange={async (checked) => {
                if (checked === true) return field.onChange(true);
                // Turning a live organisation off signs everyone out: ask first. Unticking an
                // organisation that is already inactive on the server only undoes an edit.
                if (form.formState.defaultValues?.is_active !== false) {
                  const name = getValues("name").trim() || tenant.name;
                  const ok = await confirm({
                    title: `Deactivate ${name}?`,
                    description:
                      "Everyone in this organisation is signed out and the receptionist stops answering its calls once you save.",
                    confirmLabel: "Deactivate",
                    destructive: true,
                  });
                  if (!ok) return;
                }
                field.onChange(false);
              }}
            />
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="org-active">Organisation is active</FieldLabel>
              <InfoTip label="Organisation is active" id="org-active-description">
                Inactive organisations can't sign in or take calls.
              </InfoTip>
            </div>
          </Field>
        )}
      />

      <Controller
        control={control}
        name="show_server_status"
        render={({ field }) => (
          <Field orientation="horizontal">
            <Checkbox
              id="org-server-status"
              ref={field.ref}
              name={field.name}
              checked={field.value}
              onBlur={field.onBlur}
              aria-describedby="org-server-status-description"
              onCheckedChange={(checked) => field.onChange(checked === true)}
            />
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="org-server-status">Show server status on this organisation's dashboard</FieldLabel>
              <InfoTip label="Show server status on this organisation's dashboard" id="org-server-status-description">
                Its admins and viewers see whether calls are being answered and their own problems, never other
                organisations' or the server's details.
              </InfoTip>
            </div>
          </Field>
        )}
      />

      <Controller
        control={control}
        name="appointments_enabled"
        render={({ field }) => (
          <Field orientation="horizontal">
            <Checkbox
              id="org-appointments"
              ref={field.ref}
              name={field.name}
              checked={field.value}
              onBlur={field.onBlur}
              aria-describedby="org-appointments-description"
              onCheckedChange={(checked) => field.onChange(checked === true)}
            />
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="org-appointments">Appointments for this organisation</FieldLabel>
              <InfoTip label="Appointments for this organisation" id="org-appointments-description">
                Off hides Appointments from everyone here, operators too, and the receptionist stops booking. Nothing is
                deleted: turn it on again and it all comes back.
              </InfoTip>
            </div>
          </Field>
        )}
      />

      <Controller
        control={control}
        name="branding_allowed"
        render={({ field }) => (
          <Field orientation="horizontal">
            <Checkbox
              id="org-branding"
              ref={field.ref}
              name={field.name}
              checked={field.value}
              onBlur={field.onBlur}
              aria-describedby="org-branding-description"
              onCheckedChange={(checked) => field.onChange(checked === true)}
            />
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="org-branding">Allow branding</FieldLabel>
              <InfoTip label="Allow branding" id="org-branding-description">
                Lets this organisation's owners and admins set a theme, colours, a typeface, a logo and an email footer under
                Settings → Branding. Off hides it everywhere; what they set is kept, and comes back when you turn it on again.
              </InfoTip>
            </div>
          </Field>
        )}
      />
    </FieldGroup>
  );
}
