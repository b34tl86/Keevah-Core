import { useQuery } from "@tanstack/react-query";
import { useUser } from "@/auth/auth";
import { messagesQuery } from "@/features/dashboard/api";
import { can } from "@/lib/capabilities";

/** An operator with an active organisation sees that one's messages; with none, everyone's. */
export function useMessagesScope(): { tenant_id?: number } {
  const user = useUser();
  return user.active ? { tenant_id: user.active.tenant_id } : {};
}

/** "99+" above 99, so the badge stays small. */
export const badgeText = (n: number): string => (n > 99 ? "99+" : String(n));

/** How many messages wait to be returned, or null until known (or for someone who can't see calls). */
export function useMessagesTotal(): number | null {
  const user = useUser();
  const scope = useMessagesScope();
  const query = useQuery({
    ...messagesQuery(scope, 1),
    enabled: can(user, "calls.view"),
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });
  return query.data?.total ?? null;
}
