import { useId } from "react";
import type { UseFormRegisterReturn } from "react-hook-form";
import { PasswordChecklist } from "@/components/common/PasswordChecklist";
import { PasswordInput } from "@/components/common/PasswordInput";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";

type RegisteredField = UseFormRegisterReturn & { error?: string };

/**
 * "New password" with the rules ticked off as you type, then "Confirm new password". Validate them with
 * `newPasswordSchema` (features/users/password.ts). Each field is `form.register(...)` plus its error.
 */
export function NewPasswordFields({
  value,
  newPassword: { error: newError, ...newInput },
  confirmPassword: { error: confirmError, ...confirmInput },
}: {
  /** The new password as typed (useWatch), for the checklist. */
  value: string;
  newPassword: RegisteredField;
  confirmPassword: RegisteredField;
}) {
  const id = useId();
  const ids = { new: `${id}-new`, rules: `${id}-rules`, confirm: `${id}-confirm` };
  return (
    <>
      <Field data-invalid={!!newError}>
        <FieldLabel htmlFor={ids.new}>New password</FieldLabel>
        <PasswordInput
          id={ids.new}
          autoComplete="new-password"
          aria-invalid={!!newError}
          aria-describedby={newError ? `${ids.rules} ${ids.new}-error` : ids.rules}
          {...newInput}
        />
        <PasswordChecklist id={ids.rules} value={value} invalid={!!newError} />
        <FieldError id={`${ids.new}-error`}>{newError}</FieldError>
      </Field>

      <Field data-invalid={!!confirmError}>
        <FieldLabel htmlFor={ids.confirm}>Confirm new password</FieldLabel>
        <PasswordInput
          id={ids.confirm}
          autoComplete="new-password"
          aria-invalid={!!confirmError}
          aria-describedby={confirmError ? `${ids.confirm}-error` : undefined}
          {...confirmInput}
        />
        <FieldError id={`${ids.confirm}-error`}>{confirmError}</FieldError>
      </Field>
    </>
  );
}
