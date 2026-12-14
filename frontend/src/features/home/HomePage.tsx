import { Navigate } from "react-router";
import { useUser } from "@/auth/auth";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { getHomeView } from "@/features/reception/home-view";
import { can } from "@/lib/capabilities";

// "/" opens the reception view once per visit, for whoever works from it; after that it is the dashboard, so the
// Overview link and the Dashboard button always mean the dashboard.
let landed = false;

/** "/": the dashboard. The super admin's is the whole group; everyone else's is their own organisation. */
export function HomePage() {
  const user = useUser();
  const first = !landed;
  landed = true;
  const view = getHomeView() ?? (user.active?.role === "receptionist" ? "reception" : "dashboard");
  if (first && view === "reception" && !user.is_super_admin && can(user, "dashboard.view")) {
    return <Navigate to="/reception" replace />;
  }
  return <DashboardPage />;
}
