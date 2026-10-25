import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightIcon, PhoneIcon } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { callLogKeys } from "@/features/call-logs/api";
import { useNow } from "@/hooks/use-now";
import { clockIn, dayLineIn, parseUtc } from "@/lib/format";
import { dashboardKeys, markReturned, messagesQuery, type Message } from "./api";
import { count } from "./figures";
import { SectionHead } from "./SectionHead";

/** How many messages are listed; the rest are counted. */
const SHOWN = 5;

const who = (m: Message) => m.caller_name || m.caller_id;

/** "today 14:27", or "Sat 24 Oct 16:40" for an earlier day, on `zone`'s clock. */
function whenIn(zone: string, startedAt: string, now: number): string {
  const at = parseUtc(startedAt);
  if (!at) return "";
  const day = dayLineIn(zone, at);
  return `${day === dayLineIn(zone, now) ? "today" : day} ${clockIn(zone, at).time}`;
}

/** The number to ring back, as a `tel:` address (digits, a leading +); null when there is nothing to dial. */
function dialable(number: string | null): string | null {
  const digits = number?.replace(/[^\d+*#]/g, "") ?? "";
  return /\d{3}/.test(digits) ? digits : null;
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
  const now = useNow();
  const queryClient = useQueryClient();
  const messages = useQuery(messagesQuery(scope, SHOWN));
  const card = useRef<HTMLDivElement>(null);
  const [announcement, setAnnouncement] = useState("");

  const mark = useMutation({
    mutationFn: (message: Message) => markReturned(message.id, true),
    onSuccess: async (_, message) => {
      const index = messages.data?.items.findIndex((m) => m.id === message.id) ?? 0;
      setAnnouncement(`Message from ${who(message)} marked as returned.`);
      void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
      // Still pending until the list has refreshed, so the row can't be marked twice meanwhile.
      await queryClient.invalidateQueries({ queryKey: callLogKeys.all });
      // The row has gone: carry on from the one that took its place, or the list itself.
      const buttons = card.current?.querySelectorAll<HTMLButtonElement>("button[data-mark]");
      (buttons?.[Math.min(index, buttons.length - 1)] ?? card.current)?.focus();
    },
  });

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
      <div ref={card} tabIndex={-1} className="overflow-hidden rounded-md border bg-card outline-none">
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
              {data!.items.map((m) => {
                const number = m.callback_number || m.caller_id;
                const tel = dialable(number);
                const firstLine = m.voicemail_message?.split("\n").find((line) => line.trim())?.trim();
                return (
                  <li key={m.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
                    <div className="min-w-0 flex-[1_1_16rem] space-y-0.5 text-sm">
                      <p className="[overflow-wrap:anywhere]">
                        <Link id={`${id}-${m.id}`} to={`/call-logs/${m.id}`} className="font-semibold">
                          {who(m)}
                        </Link>{" "}
                        <span className="text-muted-foreground tabular-nums">
                          · {m.caller_company && `${m.caller_company} · `}
                          <time dateTime={m.started_at}>{whenIn(clock, m.started_at, now)}</time>
                        </span>
                      </p>
                      {firstLine && (
                        <p className="line-clamp-2 text-muted-foreground [overflow-wrap:anywhere]">{firstLine}</p>
                      )}
                    </div>
                    {(tel || canMark) && (
                      <div className="flex flex-wrap items-center gap-2">
                        {tel && (
                          <Button variant="outline" asChild>
                            <a href={`tel:${tel}`} aria-label={`Call ${number}`} className="tabular-nums">
                              <PhoneIcon data-icon="inline-start" aria-hidden="true" />
                              {number}
                            </a>
                          </Button>
                        )}
                        {canMark && (
                          <Button
                            type="button"
                            variant="outline"
                            data-mark=""
                            aria-describedby={`${id}-${m.id}`}
                            disabled={mark.isPending}
                            onClick={() => mark.mutate(m)}
                          >
                            Mark as returned
                          </Button>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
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
