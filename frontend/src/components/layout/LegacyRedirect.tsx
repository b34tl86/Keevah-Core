import { Navigate, useLocation } from "react-router";

/** An old address (bookmarks, links in emails) moved: go to the new one, keeping ?query and #hash. */
export function LegacyRedirect({ to }: { to: string }) {
  const { search, hash } = useLocation();
  return <Navigate to={`${to}${search}${hash}`} replace />;
}
