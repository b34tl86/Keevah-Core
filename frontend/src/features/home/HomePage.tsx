import { useUser } from "@/auth/auth";
import { BoardPage } from "@/features/board/BoardPage";
import { DashboardPage } from "@/features/dashboard/DashboardPage";
import { isSuper } from "@/lib/roles";

/** "/": the operator gets the board of every organisation; everyone else their own organisation's page. */
export function HomePage() {
  const user = useUser();
  return isSuper(user.role) ? <BoardPage /> : <DashboardPage />;
}
