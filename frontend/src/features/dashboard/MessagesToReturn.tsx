import { cn } from "cn";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightIcon, PhoneIcon } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
import { Skeleton } from "@/components/ui/skeleton";
import { callLogKeys, markReturned } from "@/features/call-logs/api";
import { useNow } from "@/hooks/use-now";
import { clockIn, dayLineIn, parseUtc } from "@/lib/format";
import { dialable, formatPhone } from "@/lib/phone";
import { dashboardKeys, messagesQuery, type Message } from "./api";
import { count } from "./figures";
import { SectionHead } from "./SectionHead";

/** How many messages are listed; the rest are counted. */
const SHOWN = 5;

const who = (m: Message) => m.caller_name || formatPhone(m.caller_id);

/** "today 14:27", or "Sat 24 Oct 16:40" for an earlier day, on `zone`'s clock. */
function whenIn(zone: string, startedAt: string, now: number): string {
  const at = parseUtc(startedAt);
  if (!at) return "";
  const day = dayLineIn(zone, at);
  return `${day === dayLineIn(zone, now) ? "today" : day} ${clockIn(zone, at).time}`;
}

/**
 * One message: who, when (on `zone`'s clock), the first line of what they said, the number to ring and, for
 * those who may, "Mark as returned". `onMarked` runs once it is marked; the button stays busy until it settles.
 */
export function MessageRow({ message: m, zone, canMark, onMarked, leaving = false, bare = false }: {
  message: Message;
  zone?: string;
  canMark: boolean;
  onMarked: (message: Message) => void | Promise<void>;
  /** Fading out while the list refreshes. */
  leaving?: boolean;
  /** Inside a list item of its own (a swipe row): a div, not an li. */
  bare?: boolean;
}) {
  const id = useId();
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  const user = useUser();
  const now = useNow();
  const mark = useMutation({
    mutationFn: () => markReturned(m.id, true, m.tenant_id),
    onSuccess: () => onMarked(m),
    onError: () => void toast.error("Couldn't mark it as returned. Try again."),
  });
  const clock = zone ?? user.time_zone ?? "UTC";
  const number = m.callback_number || m.caller_id;
  const tel = dialable(number);
  const firstLine = m.voicemail_message?.split("\n").find((line) => line.trim())?.trim();
  const Row = bare ? "div" : "li";
  return (
    <Row
      className={cn(
        "flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3",
        leaving && "board-leave",
      )}
    >
      <div className="min-w-0 flex-[1_1_16rem] space-y-0.5 text-sm">
        <p className="[overflow-wrap:anywhere]">
          <Link id={id} to={`/call-logs/${m.id}`} className="font-semibold">
            {who(m)}
          </Link>{" "}
          <span className="text-muted-foreground tabular-nums">
            · {m.caller_company && `${m.caller_company} · `}
            <time dateTime={m.started_at}>{whenIn(clock, m.started_at, now)}</time>
          </span>
        </p>
        {firstLine && <p className="line-clamp-2 text-muted-foreground [overflow-wrap:anywhere]">{firstLine}</p>}
      </div>
      {(number || canMark) && (
        <div className="flex flex-wrap items-center gap-2">
          {tel ? (
            <Button variant="outline" className={phoneButton} asChild>
              <a href={`tel:${tel}`} aria-label={`Call ${formatPhone(number)}`} className="tabular-nums">
                <PhoneIcon data-icon="inline-start" aria-hidden="true" />
                {formatPhone(number)}
              </a>
            </Button>
          ) : (
            // Not one number ("ask for Sam, after 5"): what they said, with nothing to dial.
            number && <span className="text-sm text-muted-foreground [overflow-wrap:anywhere]">{number}</span>
          )}
          {canMark && (
            <Button
              type="button"
              variant="outline"
              data-mark=""
              className={phoneButton}
              aria-describedby={id}
              // Only the row being marked: the one that takes its place can take focus.
              disabled={mark.isPending}
              onClick={() => mark.mutate()}
            >
              Mark as returned
            </Button>
          )}
        </div>
      )}
    </Row>
  );
}

/**
 * One organisation's messages nobody has rung back yet, newest first: who, when (on the organisation's
 * clock), the first line of what they said and the number to ring. Admins mark one as returned here; it can be
 * un-marked from the call's own page. The rest are counted, with a way to all of them in the call logs.
 */
export function MessagesToReturn({ scope, zone, canMark }: {
  scope: { tenant_id?: number };
  /** The organisation's time zone. */
  zone?: string;
  /** Admins and super admins; viewers see the list without the button. */
  canMark: boolean;
}) {
  const id = useId();
  const user = useUser();
  const queryClient = useQueryClient();
  const messages = useQuery(messagesQuery(scope, SHOWN));
  const card = useRef<HTMLDivElement>(null);
  const [announcement, setAnnouncement] = useState("");
  // Where focus goes once the marked row has left the list: the row that takes its place, or the list itself.
  const refocus = useRef<{ id: number; index: number } | null>(null);
  // The row just marked fades out while the list refreshes, so it doesn't vanish with the rows below jumping up.
  const [leaving, setLeaving] = useState<number | null>(null);

  // Still pending until the list has refreshed, so the row can't be marked twice meanwhile.
  const onMarked = async (message: Message) => {
    refocus.current = { id: message.id, index: messages.data?.items.findIndex((m) => m.id === message.id) ?? 0 };
    setAnnouncement(`Message from ${who(message)} marked as returned.`);
    setLeaving(message.id);
    void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
    await queryClient.invalidateQueries({ queryKey: callLogKeys.all });
    // Gone by now; if the refresh failed, the row comes back rather than staying invisible.
    setLeaving(null);
  };

  const items = messages.data?.items;
  // After the refreshed list has rendered without the marked row (the row's own button would take focus with it).
  useEffect(() => {
    const target = refocus.current;
    if (!target || !items || items.some((m) => m.id === target.id)) return;
    refocus.current = null;
    const buttons = card.current?.querySelectorAll<HTMLButtonElement>("button[data-mark]");
    (buttons?.[Math.min(target.index, buttons.length - 1)] ?? card.current)?.focus();
  }, [items]);

  const clock = zone ?? user.time_zone ?? "UTC";
  const allLink = `/call-logs?disposition=voicemail${scope.tenant_id ? `&tenant_id=${scope.tenant_id}` : ""}`;
  const data = messages.data;
  const more = data ? data.total - data.items.length : 0;

  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title="Messages to return" note={data?.total ? `${count(data.total)} waiting` : undefined}>
        <Link to={allLink} className="inline-flex items-center gap-1 text-sm font-medium">
          All messages
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Link>
      </SectionHead>
      <span role="status" className="sr-only">
        {announcement}
      </span>
      {/* A focus target when the last message goes, so focus stays in the list rather than falling to the page. */}
      <div
        ref={card}
        tabIndex={-1}
        role="group"
        aria-labelledby={`${id}-title`}
        className="overflow-hidden rounded-md border bg-card outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {messages.isPending ? (
          <div className="space-y-3 p-4" aria-hidden="true">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : messages.isError ? (
          <ErrorState error={messages.error} onRetry={() => void messages.refetch()} />
        ) : data!.items.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm text-muted-foreground">
            Nothing waiting. Messages callers leave appear here until someone returns them.
          </p>
        ) : (
          <>
            <ul className="divide-y divide-board-rule">
              {data!.items.map((m) => (
                <MessageRow key={m.id} message={m} zone={clock} canMark={canMark} leaving={leaving === m.id} onMarked={onMarked} />
              ))}
            </ul>
            {more > 0 && (
              <p className="border-t border-board-rule px-4 py-2.5 text-sm text-muted-foreground tabular-nums">
                {count(more)} more waiting
              </p>
            )}
          </>
        )}
      </div>
    </section>
  );
}
