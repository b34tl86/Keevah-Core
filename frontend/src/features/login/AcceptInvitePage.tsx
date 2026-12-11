import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import type { z } from "zod";
import { ME_KEY, useAuth } from "@/auth/auth";
import { NewPasswordFields } from "@/components/common/NewPasswordFields";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { FormError } from "@/components/common/states";
import { useSwitchOrganisation } from "@/components/layout/use-switch-organisation";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { FieldGroup } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { applyFieldErrors } from "@/features/users/form-errors";
import { newPasswordSchema } from "@/features/users/password";
import { APP_NAME } from "@/lib/app";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { signInApi, type InvitePreview } from "./api";
import { AuthHeading, AuthLayout } from "./AuthLayout";
import { useSignin } from "./signin-look";

const TITLE = "Accept your invite";
const LINK_DEAD = "This link has expired or was already used.";
const INCOMPLETE = "This link isn't complete. Open it from your invite email again.";
const TOO_MANY = "Too many tries. Wait a minute and try again.";
const SERVER_FIELDS = ["new_password"] as const;

type Values = z.infer<typeof newPasswordSchema>;

/** The invite link's token, from "#token=…". Null when there's none. */
function tokenFrom(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token")?.trim() || null;
}

/**
 * Public: where an emailed invite lands, signed in or not. The token is read from the address's fragment (after "#",
 * so it never reaches a server log), taken out of the address bar straight away, and kept in memory only. The page
 * names the organisation first (the preview never spends the link), then asks a new person for a password, or lets
 * someone who already has an account just join. Accepting changes only the invited account, whoever is signed in.
 */
export function AcceptInvitePage() {
  useDocumentTitle(TITLE);
  const location = useLocation();
  const navigate = useNavigate();
  const { paths } = useSignin();
  const [token] = useState(() => tokenFrom(location.hash));
  const [unusable, setUnusable] = useState<string | null>(token ? null : INCOMPLETE);
  const [joined, setJoined] = useState<InvitePreview | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    // Replaces the history entry, so the token isn't left in the address bar or history.
    if (location.hash) void navigate({ pathname: location.pathname, search: location.search }, { replace: true });
  }, [location.hash, location.pathname, location.search, navigate]);

  const preview = useQuery({
    queryKey: ["invite-preview"],
    queryFn: () => signInApi.previewInvite(token!),
    enabled: token !== null && unusable === null,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });

  const moveTo = (fn: () => void) => {
    fn();
    // What was on screen has gone; say why to screen readers by moving to the new heading.
    setTimeout(() => heading.current?.focus(), 0);
  };
  const previewProblem =
    preview.error && (isStatus(preview.error, 400) || isStatus(preview.error, 422))
      ? errorMessage(preview.error) || LINK_DEAD
      : preview.error
        ? isStatus(preview.error, 429)
          ? TOO_MANY
          : errorMessage(preview.error)
        : null;
  const problem = unusable ?? previewProblem;

  const invite = preview.data;
  const title = problem ? "This link can't be used" : joined ? `You've joined ${joined.organisation}` : invite ? `Join ${invite.organisation}` : TITLE;
  const description = problem
    ? problem
    : joined
      ? undefined
      : invite
        ? invite.needs_password
          ? `Choose a password for your ${APP_NAME} account (${invite.email}), then sign in with it.`
          : `You already have a ${APP_NAME} account (${invite.email}). Join to use it for ${invite.organisation} too.`
        : "Checking your invite…";

  return (
    <AuthLayout>
      <AuthHeading ref={heading} title={title} description={description} />
      {problem || !token ? (
        <Card>
          <CardContent className="space-y-5">
            <p className="text-sm text-muted-foreground">
              Ask whoever invited you to send a new invite. If you&apos;ve already joined, sign in.
            </p>
            <Button asChild size="lg" className="w-full">
              <Link to={paths.signIn}>Go to sign in</Link>
            </Button>
          </CardContent>
        </Card>
      ) : joined ? (
        <Joined invite={joined} />
      ) : !invite ? (
        <Card aria-busy="true">
          <CardContent className="space-y-3">
            <span className="sr-only" role="status">
              Checking your invite…
            </span>
            <Skeleton className="h-9 w-full" aria-hidden="true" />
            <Skeleton className="h-9 w-full" aria-hidden="true" />
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardContent>
              <AcceptForm
                token={token}
                invite={invite}
                onJoined={() => moveTo(() => setJoined(invite))}
                onUnusable={(reason) => moveTo(() => setUnusable(reason))}
              />
            </CardContent>
          </Card>
          <Link
            to={paths.signIn}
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

/** After joining: the invited person, signed in here, can switch to the organisation; anyone else is told whose it was. */
function Joined({ invite }: { invite: InvitePreview }) {
  const { user } = useAuth();
  const switchTo = useSwitchOrganisation();
  const isThem = user !== null && user.email.toLowerCase() === invite.email.toLowerCase();
  const membership = isThem ? user.memberships.find((m) => m.tenant_name === invite.organisation) : undefined;

  if (!user) return null; // not signed in: AcceptForm has already sent them to sign in
  return (
    <Card>
      <CardContent className="space-y-5">
        {isThem ? (
          <p className="text-sm text-muted-foreground">
            {invite.organisation} is now in your list of organisations.
          </p>
        ) : (
          <div className="space-y-1 text-sm">
            <p className="font-medium">{`This invite is for ${invite.email}.`}</p>
            <p className="text-muted-foreground">
              They've joined {invite.organisation}. You're still signed in as {user.email}, and nothing changed for you.
            </p>
          </div>
        )}
        {membership ? (
          <Button size="lg" className="w-full" onClick={() => void switchTo(membership.tenant_id)}>
            Switch to {invite.organisation}
          </Button>
        ) : (
          <Button asChild size="lg" variant={isThem ? "default" : "outline"} className="w-full">
            <Link to="/">Back to {APP_NAME}</Link>
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function AcceptForm({
  token,
  invite,
  onJoined,
  onUnusable,
}: {
  token: string;
  invite: InvitePreview;
  onJoined: () => void;
  onUnusable: (reason: string) => void;
}) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const { paths } = useSignin();
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(newPasswordSchema),
    mode: "onTouched",
    defaultValues: { new_password: "", confirm_password: "" },
  });
  const { errors } = form.formState;
  const newPassword = useWatch({ control: form.control, name: "new_password" });

  useEffect(() => {
    if (invite.needs_password) form.setFocus("new_password");
  }, [form, invite.needs_password]);

  const accept = useMutation({
    mutationFn: (password?: string) => signInApi.acceptInvite(password === undefined ? { token } : { token, password }),
    meta: { handlesErrors: true },
    onSuccess: async () => {
      if (!user) {
        toast.success(
          invite.needs_password
            ? "Password set. Sign in with your email and new password."
            : `You've joined ${invite.organisation}. Sign in to use it.`,
        );
        void navigate(paths.signIn, { replace: true });
        return;
      }
      // Signed in here: ask again which organisations they can use (only the invited account changed).
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      onJoined();
    },
    onError: (error) => {
      if (isStatus(error, 400)) return onUnusable(errorMessage(error));
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const { password, token: badToken, ...rest } = error.fieldErrors;
        if (badToken) return onUnusable(LINK_DEAD);
        setFormError(applyFieldErrors(form, password ? { ...rest, new_password: password } : rest, SERVER_FIELDS));
        return;
      }
      setFormError(isStatus(error, 429) ? TOO_MANY : errorMessage(error));
    },
  });

  if (!invite.needs_password) {
    return (
      <div className="space-y-5">
        <FormError message={formError} />
        <Button
          type="button"
          size="lg"
          className="w-full"
          disabled={accept.isPending}
          onClick={() => {
            setFormError(null);
            accept.mutate(undefined);
          }}
        >
          {accept.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          Join {invite.organisation}
        </Button>
      </div>
    );
  }

  const onSubmit = form.handleSubmit((values) => {
    setFormError(null);
    accept.mutate(values.new_password);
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
        {accept.isPending ? "Joining…" : `Set password and join`}
      </Button>
    </form>
  );
}
