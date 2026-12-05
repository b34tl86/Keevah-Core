import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { callLogKeys, markReturned } from "@/features/call-logs/api";
import { dashboardKeys, type Message, type MessagePage } from "@/features/dashboard/api";
import { MessageRow } from "@/features/dashboard/MessagesToReturn";
import { api } from "@/lib/api";
import { can } from "@/lib/capabilities";
import { useMessagesScope } from "./use-messages-total";

const PAGE = 25;

/** Every message nobody has rung back yet, newest first, 25 at a time. */
export function MessagesPage() {
  const user = useUser();
  const scope = useMessagesScope();
  const queryClient = useQueryClient();
  const messages = useInfiniteQuery({
    // Under the call logs, so a call ending or a message marked returned refreshes it with them.
    queryKey: [...callLogKeys.all, "messages", "pages", scope],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      api.get<MessagePage>("/api/call-logs/messages", { ...scope, limit: PAGE, offset: pageParam }, signal),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
    return queryClient.invalidateQueries({ queryKey: callLogKeys.all });
  };

  const onMarked = async (message: Message) => {
    toast("Marked as returned", {
      action: {
        label: "Undo",
        onClick: () => {
          void markReturned(message.id, false, message.tenant_id)
            .then(refresh)
            .catch(() => toast.error("Couldn't undo. Try again from the call's page."));
        },
      },
    });
    await refresh();
  };

  const items = messages.data?.pages.flatMap((p) => p.items) ?? [];
  const total = messages.data?.pages[0]?.total ?? 0;
  const canMark = can(user, "calls.mark_returned");

  return (
    <div className="space-y-6">
      <PageHeader title="Messages to return" description={total ? `${total} waiting` : undefined} />
      {messages.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-16 w-full" />
          ))}
        </div>
      ) : messages.isError ? (
        <ErrorState error={messages.error} onRetry={() => void messages.refetch()} />
      ) : items.length === 0 ? (
        <p className="rounded-md border bg-card px-4 py-10 text-center text-sm text-muted-foreground">
          No messages to return.
        </p>
      ) : (
        <>
          <ul className="divide-y divide-board-rule overflow-hidden rounded-md border bg-card">
            {items.map((m) => (
              <MessageRow key={m.id} message={m} canMark={canMark} onMarked={onMarked} />
            ))}
          </ul>
          {messages.hasNextPage && (
            <div className="flex justify-center">
              <Button
                type="button"
                variant="outline"
                className="min-h-11"
                disabled={messages.isFetchingNextPage}
                onClick={() => void messages.fetchNextPage()}
              >
                Load more
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
