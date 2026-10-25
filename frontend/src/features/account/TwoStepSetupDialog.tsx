import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { AuthenticatorKey } from "@/components/common/AuthenticatorKey";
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
import { APP_NAME } from "@/lib/app";
import { sixDigitCode, stripSpaces } from "@/lib/codes";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { accountApi, accountKeys, invalidateAccountSecurity, type TwoStepSetup } from "./api";

/**
 * Set up two-step sign-in: password, then scan and confirm a code, then save the recovery codes.
 * Closing it before the code is confirmed changes nothing. Once it's on, the recovery codes are on
 * screen and the dialog only closes from Done, after they're saved.
 */
export function TwoStepSetupDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const queryClient = useQueryClient();
  const [showingCodes, setShowingCodes] = useState(false);

  const onDialogOpenChange = (next: boolean) => {
    if (next || !showingCodes) onOpenChange(next);
  };
  const done = () => {
    setShowingCodes(false);
    onOpenChange(false);
    invalidateAccountSecurity(queryClient);
    toast.success("Two-step sign-in is on. Other devices have been signed out.");
  };

  return (
    <Dialog open={open} onOpenChange={onDialogOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md" showCloseButton={!showingCodes}>
        <SetupFlow onCodes={() => setShowingCodes(true)} onDone={done} />
      </DialogContent>
    </Dialog>
  );
}

function SetupFlow({ onCodes, onDone }: { onCodes: () => void; onDone: () => void }) {
  const me = useUser();
  const [setup, setSetup] = useState<TwoStepSetup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);

  if (codes) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle>Save your recovery codes</DialogTitle>
          <DialogDescription>Two-step sign-in is on.</DialogDescription>
        </DialogHeader>
        <RecoveryCodes codes={codes} account={me.email} onDone={onDone} />
      </div>
    );
  }
  if (setup) {
    return (
      <ScanStep
        setup={setup}
        onEnabled={(next) => {
          setCodes(next);
          onCodes();
        }}
      />
    );
  }
  return <PasswordStep onStarted={setSetup} />;
}

const passwordSchema = z.object({ current_password: z.string().min(1, "Enter your current password.") });
type PasswordValues = z.infer<typeof passwordSchema>;

function PasswordStep({ onStarted }: { onStarted: (setup: TwoStepSetup) => void }) {
  const id = useId();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    mode: "onTouched",
    defaultValues: { current_password: "" },
  });
  const { errors } = form.formState;

  const mutation = useMutation({
    mutationFn: (v: PasswordValues) => accountApi.startTwoStepSetup(v.current_password),
    meta: { handlesErrors: true },
    onSuccess: onStarted,
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // 400: a wrong password.
        setFormError(applyFieldErrors(form, error.fieldErrors, ["current_password"]));
      } else {
        setFormError(errorMessage(error));
        // 409: it's already on (another tab, say). Show the real state behind the dialog.
        if (isStatus(error, 409)) void queryClient.invalidateQueries({ queryKey: accountKeys.twoStep });
      }
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    mutation.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Set up two-step sign-in</DialogTitle>
        <DialogDescription>
          You&apos;ll need an authenticator app on your phone. Enter your password to start.
        </DialogDescription>
      </DialogHeader>
      <FormError message={formError} />
      <FieldGroup>
        <CurrentPasswordField
          id={`${id}-password`}
          error={errors.current_password?.message}
          {...form.register("current_password")}
        />
      </FieldGroup>
      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Checking…" : "Continue"}
        </Button>
      </DialogFooter>
    </form>
  );
}

const APP_CODE = "Enter the 6-digit code from your authenticator app.";
const codeSchema = z.object({ code: sixDigitCode(APP_CODE, APP_CODE) });
type CodeValues = z.infer<typeof codeSchema>;

function ScanStep({ setup, onEnabled }: { setup: TwoStepSetup; onEnabled: (codes: string[]) => void }) {
  const id = useId();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<CodeValues>({
    resolver: zodResolver(codeSchema),
    mode: "onTouched",
    defaultValues: { code: "" },
  });
  const { errors } = form.formState;
  const codeId = `${id}-code`;

  const mutation = useMutation({
    mutationFn: (v: CodeValues) => accountApi.enableTwoStep(stripSpaces(v.code)),
    meta: { handlesErrors: true },
    onSuccess: (r) => onEnabled(r.recovery_codes),
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        // 400: a wrong code.
        setFormError(applyFieldErrors(form, error.fieldErrors, ["code"]));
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
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Scan this with your authenticator app</DialogTitle>
        <DialogDescription>Then enter the 6-digit code the app shows for {APP_NAME}.</DialogDescription>
      </DialogHeader>

      <FormError message={formError} />

      <AuthenticatorKey setup={setup} className="justify-items-center sm:justify-items-start" />

      <FieldGroup>
        <Field data-invalid={!!errors.code}>
          <FieldLabel htmlFor={codeId}>Code from the app</FieldLabel>
          {/* The password step has gone, taking focus with it: carry on in the code field. */}
          <OneTimeCodeField
            id={codeId}
            autoFocus
            aria-invalid={!!errors.code}
            aria-describedby={errors.code ? `${codeId}-error` : undefined}
            {...form.register("code")}
          />
          <FieldError id={`${codeId}-error`}>{errors.code?.message}</FieldError>
        </Field>
      </FieldGroup>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline">
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {mutation.isPending ? "Turning on…" : "Turn on"}
        </Button>
      </DialogFooter>
    </form>
  );
}
