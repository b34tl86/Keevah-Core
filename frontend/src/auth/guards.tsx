import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { ErrorState } from "@/components/common/states";
import { Spinner } from "@/components/ui/spinner";
import { ForbiddenPage } from "@/features/errors/ErrorPages";
import { APPOINTMENT_CAPS, canAny, type Capability } from "@/lib/capabilities";
import { loginUrlFor } from "@/lib/safe-next";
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

/** Platform pages: operators only; everyone else gets the in-shell 403 page. The API enforces it too. */
export function RequireRole({ children }: { children?: ReactNode }) {
  const { user } = useAuth();
  if (!user?.is_super_admin) return <ForbiddenPage />;
  return children ?? <Outlet />;
}

/** Renders the in-shell 403 page unless the person has the capability (or, for a list, any one of them) in the
 * organisation they're using. Operators pass. The API enforces it too. */
export function RequireCap({ cap, children }: { cap: Capability | readonly Capability[]; children?: ReactNode }) {
  const { user } = useAuth();
  const caps = typeof cap === "string" ? [cap] : cap;
  if (!canAny(user, caps)) {
    // Every listed one is an Appointments permission and the organisation has the feature off: say that, not "your role".
    const off = user?.active?.appointments_enabled === false && caps.every((c) => APPOINTMENT_CAPS.includes(c));
    return <ForbiddenPage appointmentsOff={off} />;
  }
  return children ?? <Outlet />;
}

/** /login: already signed-in users skip straight to where they were going. */
export function PublicOnly({ children }: { children?: ReactNode }) {
  const { status } = useAuth();
  if (status === "loading") return <FullPageSpinner />;
  return children ?? <Outlet />;
}
