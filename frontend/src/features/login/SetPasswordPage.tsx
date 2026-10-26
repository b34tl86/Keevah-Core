import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import type { z } from "zod";
import { NewPasswordFields } from "@/components/common/NewPasswordFields";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { newPasswordSchema } from "@/features/users/password";
import { APP_NAME } from "@/lib/app";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { signInApi } from "./api";
import { AuthHeading, AuthLayout } from "./AuthLayout";

const TITLE = "Set your password";
const LINK_DEAD = "This link has expired or was already used.";
const INCOMPLETE = "This link isn't complete. Open it from your invite email again.";
const SERVER_FIELDS = ["new_password"] as const;

type Values = z.infer<typeof newPasswordSchema>;

/** The invite link's token, from "#token=…". Null when there's none. */
function tokenFrom(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token")?.trim() || null;
}

/**
 * Public: where an emailed invite lands. The token is read from the address's fragment (after "#", so it never
 * reaches a server log), taken out of the address bar straight away, and kept in memory only: never in the query
 * string, storage or a log. Setting the password follows the password-reset rules; then the person signs in.
 */
export function SetPasswordPage() {
  useDocumentTitle(TITLE);
  const location = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => tokenFrom(location.hash));
  // Why the link can't be used, once we know; the form gives way to it.
  const [unusable, setUnusable] = useState<string | null>(token ? null : INCOMPLETE);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    // Replaces the history entry (history.replaceState), so the token isn't left in the address bar or history.
    if (location.hash) navigate({ pathname: location.pathname, search: location.search }, { replace: true });
  }, [location.hash, location.pathname, location.search, navigate]);

  const onUnusable = (reason: string) => {
    setUnusable(reason);
    // The form has gone; say why to screen readers by moving to the new heading.
    setTimeout(() => heading.current?.focus(), 0);
  };

  const onDone = () => {
    toast.success("Password set. Sign in with your email and new password.");
    navigate("/login", { replace: true });
  };

  return (
    <AuthLayout>
      <AuthHeading
        ref={heading}
        title={unusable ? "This link can't be used" : TITLE}
        description={
          unusable ?? `Choose a password for your ${APP_NAME} account, then sign in with your work email and the new password.`
        }
      />
      {unusable || !token ? (
        <Card>
          <CardContent className="space-y-5">
            <p className="text-sm text-muted-foreground">
              Ask whoever invited you to send a new invite. If you&apos;ve already set your password, sign in with it.
            </p>
            <Button asChild size="lg" className="w-full">
              <Link to="/login">Go to sign in</Link>
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardContent>
              <PasswordForm token={token} onDone={onDone} onUnusable={onUnusable} />
            </CardContent>
          </Card>
          <Link
            to="/login"
            className="mt-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
          >
            <ArrowLeftIcon className="size-4" aria-hidden="true" />
            Back to sign in
          </Link>
        </>
      )}
    </AuthLayout>
  );
}

function PasswordForm({
  token,
  onDone,
  onUnusable,
}: {
  token: string;
  onDone: () => void;
  onUnusable: (reason: string) => void;
}) {
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(newPasswordSchema),
    mode: "onTouched",
    defaultValues: { new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  useEffect(() => {
    form.setFocus("new_password");
  }, [form]);

  const accept = useMutation({
    mutationFn: (values: Values) => signInApi.acceptInvite({ token, password: values.new_password }),
    meta: { handlesErrors: true },
    onSuccess: onDone,
    onError: (error) => {
      // 400: every unusable link gets the same answer (expired, used, cancelled, or the account was switched off).
      if (isStatus(error, 400)) return onUnusable(errorMessage(error));
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const { password, token: badToken, ...rest } = error.fieldErrors;
        if (badToken) return onUnusable(LINK_DEAD);
        // 422: a password the rules don't allow. The link still works, so they can choose another.
        setFormError(applyFieldErrors(form, password ? { ...rest, new_password: password } : rest, SERVER_FIELDS));
        return;
      }
      setFormError(isStatus(error, 429) ? "Too many tries. Wait a minute and try again." : errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    accept.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <FormError message={formError} />
      <FieldGroup>
        <NewPasswordFields
          value={newPassword}
          newPassword={{ ...form.register("new_password"), error: errors.new_password?.message }}
          confirmPassword={{ ...form.register("confirm_password"), error: errors.confirm_password?.message }}
        />
      </FieldGroup>
      <Button type="submit" size="lg" className="w-full" disabled={accept.isPending}>
        {accept.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {accept.isPending ? "Setting…" : "Set password"}
      </Button>
    </form>
  );
}
