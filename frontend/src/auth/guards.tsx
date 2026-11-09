import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { ErrorState } from "@/components/common/states";
import { Spinner } from "@/components/ui/spinner";
import { ForbiddenPage } from "@/features/errors/ErrorPages";
import { canAny, type Capability } from "@/lib/capabilities";
import { loginUrlFor } from "@/lib/safe-next";
import type { Role } from "@/types/api";
import { useAuth } from "./auth";

function FullPageSpinner() {
  return (
    <div className="flex min-h-svh items-center justify-center" role="status" aria-label="Loading">
      <Spinner className="size-6 text-muted-foreground" />
    </div>
  );
}

/** Signed-in users only. Others go to /login with the full path + query kept in ?next=. */
export function RequireAuth({ children }: { children?: ReactNode }) {
  const { status, error, retry } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullPageSpinner />;
  if (status === "error") {
    return (
      <div className="flex min-h-svh items-center justify-center p-6">
        <ErrorState error={error} onRetry={retry} className="max-w-md" />
      </div>
    );
  }
  if (status === "anonymous") return <Navigate to={loginUrlFor(location)} replace />;
  return children ?? <Outlet />;
}

/** Renders the in-shell 403 page for roles that can't use this route. The API enforces it too. */
export function RequireRole({ roles, children }: { roles: readonly Role[]; children?: ReactNode }) {
  const { user } = useAuth();
  if (!user || !roles.includes(user.role)) return <ForbiddenPage />;
  return children ?? <Outlet />;
}

/** Renders the in-shell 403 page unless the person has the capability (or, for a list, any one of them) in the
 * organisation they're using. Operators pass. The API enforces it too. */
export function RequireCap({ cap, children }: { cap: Capability | readonly Capability[]; children?: ReactNode }) {
  const { user } = useAuth();
  if (!canAny(user, typeof cap === "string" ? [cap] : cap)) return <ForbiddenPage />;
  return children ?? <Outlet />;
}

/** /login: already signed-in users skip straight to where they were going. */
export function PublicOnly({ children }: { children?: ReactNode }) {
  const { status } = useAuth();
  if (status === "loading") return <FullPageSpinner />;
  return children ?? <Outlet />;
}
