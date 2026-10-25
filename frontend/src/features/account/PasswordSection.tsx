import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { EyeIcon, EyeOffIcon } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Section } from "@/components/common/Section";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { passwordError } from "@/features/users/password";
import { PasswordChecklist } from "@/components/common/PasswordChecklist";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import { accountApi, accountKeys } from "./api";

const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Enter your current password."),
    new_password: z.string().superRefine((value, ctx) => {
      const problem = value ? passwordError(value) : "Enter a new password.";
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
    confirm_password: z.string(),
  })
  .refine((v) => v.new_password !== v.current_password, {
    path: ["new_password"],
    message: "Choose a password you aren't using now.",
  })
  .refine((v) => v.confirm_password === v.new_password, {
    path: ["confirm_password"],
    message: "The passwords don't match.",
  });
type PasswordValues = z.infer<typeof passwordSchema>;
const SERVER_FIELDS = ["current_password", "new_password"] as const;

export function PasswordSection() {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const [show, setShow] = useState(false);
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
      setShow(false);
      toast.success("Password changed. Your other devices have been signed out.");
      void queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
      void queryClient.invalidateQueries({ queryKey: accountKeys.activity });
    },
    onError: (error) => {
      if (isStatus(error, 400)) {
        form.setError("current_password", { type: "server", message: errorMessage(error) });
        form.setFocus("current_password");
      } else if (isStatus(error, 422)) {
        setFormError(applyFieldErrors(form, (error as ApiError).fieldErrors, SERVER_FIELDS));
      } else {
        setFormError(errorMessage(error));
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const toggle = (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      className="absolute top-1/2 right-1 -translate-y-1/2"
      aria-label={show ? "Hide passwords" : "Show passwords"}
      aria-pressed={show}
      onClick={() => setShow((s) => !s)}
    >
      {show ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
    </Button>
  );

  return (
    <Section
      id="password"
      title="Password"
      description="Changing it signs you out everywhere except this browser."
    >
      <form onSubmit={onSubmit} noValidate className="grid max-w-md gap-4">
        <FormError message={formError} />
        <FieldGroup>
          <Field data-invalid={!!errors.current_password}>
            <FieldLabel htmlFor={`${id}-current`}>Current password</FieldLabel>
            <div className="relative">
              <Input
                id={`${id}-current`}
                type={show ? "text" : "password"}
                autoComplete="current-password"
                spellCheck={false}
                className="pr-10"
                aria-invalid={!!errors.current_password}
                aria-describedby={errors.current_password ? `${id}-current-error` : undefined}
                {...form.register("current_password")}
              />
              {toggle}
            </div>
            <FieldError id={`${id}-current-error`}>{errors.current_password?.message}</FieldError>
          </Field>

          <Field data-invalid={!!errors.new_password}>
            <FieldLabel htmlFor={`${id}-new`}>New password</FieldLabel>
            <Input
              id={`${id}-new`}
              type={show ? "text" : "password"}
              autoComplete="new-password"
              spellCheck={false}
              aria-invalid={!!errors.new_password}
              aria-describedby={`${id}-rules${errors.new_password ? ` ${id}-new-error` : ""}`}
              {...form.register("new_password")}
            />
            <PasswordChecklist id={`${id}-rules`} value={newPassword} invalid={!!errors.new_password} />
            <FieldError id={`${id}-new-error`}>{errors.new_password?.message}</FieldError>
          </Field>

          <Field data-invalid={!!errors.confirm_password}>
            <FieldLabel htmlFor={`${id}-confirm`}>Confirm new password</FieldLabel>
            <Input
              id={`${id}-confirm`}
              type={show ? "text" : "password"}
              autoComplete="new-password"
              spellCheck={false}
              aria-invalid={!!errors.confirm_password}
              aria-describedby={errors.confirm_password ? `${id}-confirm-error` : undefined}
              {...form.register("confirm_password")}
            />
            <FieldError id={`${id}-confirm-error`}>{errors.confirm_password?.message}</FieldError>
          </Field>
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
