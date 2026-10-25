import { DashboardPage } from "@/features/dashboard/DashboardPage";

/** "/": the dashboard. The super admin's is the whole group; everyone else's is their own organisation. */
export function HomePage() {
  return <DashboardPage />;
}
