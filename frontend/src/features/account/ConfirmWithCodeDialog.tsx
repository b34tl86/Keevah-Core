import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { OneTimeCodeField } from "@/components/common/OneTimeCodeField";
import { CurrentPasswordField } from "@/components/common/PasswordInput";
import { RecoveryCodes } from "@/components/common/RecoveryCodes";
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
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { keepFieldFocus, sixDigitCode, stripSpaces } from "@/lib/codes";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { accountApi, invalidateAccountSecurity } from "./api";

const APP_CODE = "Enter the 6-digit code from your authenticator app.";
const currentPassword = z.string().min(1, "Enter your current password.");
// The code's rule depends on where it comes from: the app, or the saved recovery codes.
const schema = z.discriminatedUnion("method", [
  z.object({ current_password: currentPassword, method: z.literal("totp"), code: sixDigitCode(APP_CODE, APP_CODE) }),
  z.object({
    current_password: currentPassword,
    method: z.literal("recovery_code"),
    code: z.string().trim().min(1, "Enter one of your recovery codes."),
  }),
]);
type Values = z.infer<typeof schema>;
const FIELDS = ["current_password", "code"] as const;

export type CodePurpose = "turn-off" | "new-codes";

const COPY: Record<CodePurpose, { title: string; description: string; confirm: string; busy: string }> = {
  "turn-off": {
    title: "Turn off two-step sign-in?",
    description: "Confirm with your password and a code. Other devices will be signed out.",
    confirm: "Turn off",
    busy: "Turning off…",
  },
  "new-codes": {
    title: "Make new recovery codes",
    description: "Your old recovery codes stop working as soon as the new ones are made. Confirm with your password and a code.",
    confirm: "Make new codes",
    busy: "Making codes…",
  },
};

/**
 * Turning two-step sign-in off, or replacing the recovery codes: both need the password and a current
 * code (from the app, or a recovery code). New codes are shown once, inside the dialog, and the dialog
 * can't be dismissed until they're saved.
 */
export function ConfirmWithCodeDialog({
  purpose,
  open,
  onOpenChange,
}: {
  purpose: CodePurpose;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [showingCodes, setShowingCodes] = useState(false);
  const close = () => {
    setShowingCodes(false);
    onOpenChange(false);
  };
  // While new codes are on screen, Escape and clicking outside don't close it: Done does, once they're saved.
  const onDialogOpenChange = (next: boolean) => {
    if (next || !showingCodes) onOpenChange(next);
  };
  return (
    <Dialog open={open} onOpenChange={onDialogOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" showCloseButton={!showingCodes}>
        <CodeForm purpose={purpose} onCodes={() => setShowingCodes(true)} onDone={close} />
      </DialogContent>
    </Dialog>
  );
}

function CodeForm({ purpose, onCodes, onDone }: { purpose: CodePurpose; onCodes: () => void; onDone: () => void }) {
  const me = useUser();
  const id = useId();
  const queryClient = useQueryClient();
  const copy = COPY[purpose];
  const [formError, setFormError] = useState<string | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { current_password: "", code: "", method: "totp" },
  });
  const { errors } = form.formState;
  const method = useWatch({ control: form.control, name: "method" });
  const recovery = method === "recovery_code";

  const mutation = useMutation({
    mutationFn: (v: Values) => {
      // The schema has already trimmed a recovery code.
      const code = v.method === "totp" ? stripSpaces(v.code) : v.code;
      const body = { current_password: v.current_password, code, method: v.method };
      return purpose === "turn-off"
        ? accountApi.disableTwoStep(body).then(() => null)
        : accountApi.newRecoveryCodes(body).then((r) => r.recovery_codes);
    },
    meta: { handlesErrors: true },
    onSuccess: (newCodes) => {
      if (newCodes) {
        setCodes(newCodes);
        onCodes();
        return;
      }
      invalidateAccountSecurity(queryClient);
      toast.success("Two-step sign-in is off. Other devices have been signed out.");
      onDone();
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // 400: a wrong password or a wrong code, each on its own field.
        setFormError(applyFieldErrors(form, error.fieldErrors, FIELDS));
      } else {
        // 403: the sign-in policy requires it. 409: it isn't on. 429: too many tries.
        setFormError(errorMessage(error));
        if (isStatus(error, 403) || isStatus(error, 409)) invalidateAccountSecurity(queryClient);
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  const switchMethod = () => {
    form.setValue("method", recovery ? "totp" : "recovery_code");
    form.setValue("code", "");
    form.clearErrors("code");
    form.setFocus("code");
  };

  if (codes) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle>Save your new recovery codes</DialogTitle>
          <DialogDescription>Your old recovery codes no longer work.</DialogDescription>
        </DialogHeader>
        <RecoveryCodes
          codes={codes}
          account={me.email}
          onDone={() => {
            invalidateAccountSecurity(queryClient);
            onDone();
          }}
        />
      </div>
    );
  }

  const codeId = `${id}-code`;
  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{copy.title}</DialogTitle>
        <DialogDescription>{copy.description}</DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <FieldGroup>
        <CurrentPasswordField
          id={`${id}-password`}
          error={errors.current_password?.message}
          {...form.register("current_password")}
        />

        <Field data-invalid={!!errors.code}>
          <FieldLabel htmlFor={codeId}>{recovery ? "Recovery code" : "Code from your authenticator app"}</FieldLabel>
          <OneTimeCodeField
            id={codeId}
            recovery={recovery}
            aria-invalid={!!errors.code}
            aria-describedby={errors.code ? `${codeId}-error` : undefined}
            {...form.register("code")}
          />
          <FieldError id={`${codeId}-error`}>{errors.code?.message}</FieldError>
          <div>
            <Button type="button" variant="link" className="h-auto px-0" onClick={switchMethod} {...keepFieldFocus}>
              {recovery ? "Use a code from the app instead" : "Use a recovery code instead"}
            </Button>
          </div>
        </Field>
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" variant={purpose === "turn-off" ? "destructive" : "default"} disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? copy.busy : copy.confirm}
        </Button>
      </DialogFooter>
    </form>
  );
}
