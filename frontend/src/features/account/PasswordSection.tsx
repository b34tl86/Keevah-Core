import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { NewPasswordFields } from "@/components/common/NewPasswordFields";
import { CurrentPasswordField } from "@/components/common/PasswordInput";
import { Section } from "@/components/common/Section";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { FieldGroup } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { newPasswordSchema } from "@/features/users/password";
import { ApiError, errorMessage } from "@/lib/errors";
import { accountApi, invalidateAccountSecurity } from "./api";

const passwordSchema = z
  .object({ current_password: z.string().min(1, "Enter your current password.") })
  .and(newPasswordSchema)
  .refine((v) => v.new_password !== v.current_password, {
    path: ["new_password"],
    message: "Choose a password you aren't using now.",
  });
type PasswordValues = z.infer<typeof passwordSchema>;
const SERVER_FIELDS = ["current_password", "new_password"] as const;

export function PasswordSection() {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  // Bumped after a change, so the fields remount empty and hidden again.
  const [changes, setChanges] = useState(0);
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    mode: "onTouched",
    defaultValues: { current_password: "", new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  const mutation = useMutation({
    mutationFn: (v: PasswordValues) =>
      accountApi.changePassword({ current_password: v.current_password, new_password: v.new_password }),
    meta: { handlesErrors: true },
    onSuccess: () => {
      form.reset();
      setChanges((n) => n + 1);
      toast.success("Password changed. Your other devices have been signed out.");
      invalidateAccountSecurity(queryClient);
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // 400: a wrong current password. 422: a new password the server won't take.
        setFormError(applyFieldErrors(form, error.fieldErrors, SERVER_FIELDS));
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
      id="password"
      title="Password"
      description="Changing it signs you out everywhere except this browser."
    >
      <form onSubmit={onSubmit} noValidate className="grid max-w-md gap-4">
        <FormError message={formError} />
        <FieldGroup key={changes}>
          <CurrentPasswordField
            id={`${id}-current`}
            error={errors.current_password?.message}
            {...form.register("current_password")}
          />
          <NewPasswordFields
            value={newPassword}
            newPassword={{ ...form.register("new_password"), error: errors.new_password?.message }}
            confirmPassword={{ ...form.register("confirm_password"), error: errors.confirm_password?.message }}
          />
        </FieldGroup>
        <div>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            {mutation.isPending ? "Changing…" : "Change password"}
          </Button>
        </div>
      </form>
    </Section>
  );
}
