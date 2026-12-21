import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LinkIcon, MailIcon, SearchXIcon, UsersIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";
import { Link, useHref, useLocation, useNavigate, useOutletContext, useParams } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { DispositionBadge, FlaggedBadge, MeetingBadge, NeedsAttentionBadge, SpamBadge, SpokenBadge, TestBadge } from "@/components/common/badges";
import { BlockCallerButton } from "@/features/call-blocking/BlockCallerButton";
import { SPAM_REASONS } from "@/lib/status";
import { PhoneNumber } from "@/components/common/PhoneNumber";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Empty, EmptyContent, EmptyHeader, EmptyMedia } from "@/components/ui/empty";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useIsMobile } from "@/hooks/use-mobile";
import { CallAppointments } from "@/features/appointments/CallAppointments";
import { dashboardKeys } from "@/features/dashboard/api";
import { useTenantNames } from "@/features/tenants/api";
import { useCallLogFilters } from "./useCallLogFilters";
import { useCallLogZone } from "./useCallLogZone";
import { callReasonLabel } from "@/lib/callReasons";
import { errorMessage, isStatus } from "@/lib/errors";
import { formatClock, formatDateTimeWithZone, formatDuration, formatTime, humanize } from "@/lib/format";
import { can } from "@/lib/capabilities";
import type { CallLogDetail, CallRecording, MeetingRecord, SecurityFlag, TranscriptEntry } from "@/types/api";
import { DeliveryHistory } from "./DeliveryHistory";
import { callLogKeys, callLogQuery, markReturned, resendSummary } from "./api";
import { callBackNumber } from "./call-back";
import { useMarkReturned } from "./use-mark-returned";
import { meetingEmailLine, meetingEndLine, meetingNotesLine, meetingPersonKind, meetingPersonLine, returnCallLine, TRANSCRIPT_HIDDEN } from "./copy";
import type { CallLogsOutletContext } from "./CallLogsPage";
import { spokenBadge } from "./language";
import { RecordingActions, RecordingPlayer } from "./RecordingPlayer";
import { ShareCallDialog } from "./ShareCallDialog";
import { callerIdReceived, staffMatchDetail } from "./staff-match";
import { transferLine } from "./transfers";

const isCallId = (value: string) => /^\d{1,12}$/.test(value);

/** The telephony service's end reasons, in plain words. Unknown (newer) reasons are shown humanized. */
const END_REASONS: Record<string, string> = {
  caller_hangup: "The caller hung up",
  end_call: "The AI finished the call",
  transferred: "Put through to a member of staff",
  taken_over: "A member of staff took it from the dashboard",
  caller_pressed_0: "The caller pressed 0 for a person",
  no_input: "The caller stayed silent",
  connect_failed: "The AI couldn't be reached",
  bridge_closed: "The AI connection dropped",
  max_duration: "The call reached the time limit",
  shutdown: "The phone service restarted",
  error: "A system error ended the call",
  blocked_hang_up: "Blocked: hung up before the AI answered",
  blocked_message: "Blocked: heard the blocked-caller message, then hung up",
  blocked_fallback: "Blocked: sent to the fallback extension, not the AI",
};

const describeEndReason = (reason: string) => END_REASONS[reason] ?? humanize(reason);

/**
 * /call-logs/:callId. The sheet is open for as long as this route is mounted; closing it (✕, Esc,
 * the overlay) navigates back to the list with its filters. Deep links work: the list loads behind.
 */
export function CallDetailRoute() {
  const { callId = "" } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const outlet = useOutletContext<CallLogsOutletContext | undefined>();
  const phone = useIsMobile();
  // On a phone the call is a screen of its own: closing goes back to where it was opened from (the list, Messages).
  const close = () =>
    phone && ((window.history.state as { idx?: number } | null)?.idx ?? 0) > 0
      ? navigate(-1) : navigate({ pathname: "/call-logs", search: location.search });

  return (
    <Sheet open onOpenChange={(open) => !open && close()}>
      <SheetContent
        side={phone ? "bottom" : "right"}
        className={cn(
          "w-full gap-0 data-[side=right]:sm:max-w-2xl",
          phone && "data-[side=bottom]:h-dvh data-[side=bottom]:max-h-none data-[side=bottom]:border-t-0 rounded-none [&>button]:size-11",
        )}
        // There's no trigger to return to; the row that opened this call is the natural place.
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          outlet?.returnFocus(callId);
        }}
        // Clicking a toast (e.g. "Link copied") isn't a reason to close the call.
        onInteractOutside={(e) => {
          if (e.target instanceof Element && e.target.closest("[data-sonner-toaster]")) e.preventDefault();
        }}
      >
        <CallDetail callId={callId} onClose={close} />
      </SheetContent>
    </Sheet>
  );
}

function CallDetail({ callId, onClose }: { callId: string; onClose: () => void }) {
  const valid = isCallId(callId);
  const detail = useQuery({ ...callLogQuery(callId), enabled: valid });

  if (!valid || isStatus(detail.error, 404)) return <CallNotFound onClose={onClose} />;
  if (detail.isError) {
    return (
      <>
        <SheetHeader className="sr-only">
          <SheetTitle>Call details</SheetTitle>
          <SheetDescription>This call couldn't be loaded.</SheetDescription>
        </SheetHeader>
        <ErrorState
          error={detail.error}
          title="Couldn't load this call"
          onRetry={() => void detail.refetch()}
          className="flex-1"
        />
      </>
    );
  }
  if (detail.isPending) return <CallDetailSkeleton />;
  return <CallDetailView call={detail.data} />;
}

function CallNotFound({ onClose }: { onClose: () => void }) {
  return (
    <Empty className="flex-1 py-12">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <SearchXIcon aria-hidden="true" />
        </EmptyMedia>
        <SheetTitle>Call not found</SheetTitle>
        <SheetDescription>This call doesn't exist, or you don't have access to it.</SheetDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button variant="outline" onClick={onClose}>
          Back to call logs
        </Button>
      </EmptyContent>
    </Empty>
  );
}

function CallDetailSkeleton() {
  return (
    <div aria-busy="true" className="flex min-h-0 flex-1 flex-col">
      <SheetHeader className="border-b pr-12">
        <SheetTitle tabIndex={-1} className="sr-only">Loading call details</SheetTitle>
        <SheetDescription className="sr-only">Loading…</SheetDescription>
        <div aria-hidden="true" className="space-y-2">
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-4 w-64" />
        </div>
      </SheetHeader>
      <div aria-hidden="true" className="space-y-6 p-4">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="space-y-1.5">
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-4 w-24" />
            </div>
          ))}
        </div>
        <div className="space-y-2">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
        </div>
        <div className="space-y-3">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-14 w-3/4" />
          <Skeleton className="ml-auto h-14 w-2/3" />
          <Skeleton className="h-14 w-3/4" />
        </div>
      </div>
    </div>
  );
}

function CallDetailView({ call }: { call: CallLogDetail }) {
  const user = useUser();
  const phone = useIsMobile();
  const tenantNames = useTenantNames();
  // Read in the zone the list behind it is read in: a super admin filtered to one organisation gets its zone.
  const zone = useCallLogZone(useCallLogFilters().filters.tenant_id);
  // The caller's number stays whole on its own line, however the company before it wraps.
  const company = call.caller_company || call.contact_company;
  const subtitle = (
    <>
      {company}
      {company && call.caller_id && " · "}
      {call.caller_id && <PhoneNumber value={call.caller_id} />}
    </>
  );
  const audioRef = useRef<HTMLAudioElement>(null);
  // The audio and its file need both: the transcript's right is checked with the recording's.
  const canListen = can(user, "recordings.listen") && can(user, "calls.transcripts");
  const recording = call.recording ? (
    <RecordingSection
      call={call}
      recording={call.recording}
      canListen={canListen}
      audioRef={audioRef}
      can={{ download: can(user, "recordings.download") && can(user, "calls.transcripts"), delete: can(user, "recordings.delete") }}
    />
  ) : null;
  const seek =
    call.recording?.state === "recorded" && canListen
      ? (ms: number) => {
          const audio = audioRef.current;
          if (!audio) return;
          audio.currentTime = ms / 1000;
          void audio.play?.()?.catch(() => undefined);
        }
      : undefined;
  const actionItems = call.action_items?.filter((item) => item.trim()) ?? [];
  const transfers = transferLine(call);

  const meta: Array<{ label: string; value: ReactNode; mono?: boolean; wide?: boolean }> = [
    { label: "Started", value: formatDateTimeWithZone(call.started_at, zone), mono: true },
    { label: "Duration", value: formatDuration(call.duration_seconds), mono: true },
    ...(user.is_super_admin ? [{ label: "Organisation", value: tenantNames.get(call.tenant_id) ?? "—" }] : []),
    { label: "Reference", value: call.reference_number || "—", mono: Boolean(call.reference_number) },
    { label: "Reason", value: callReasonLabel(call.intent_detected) },
    {
      label: "Transferred to",
      value: call.transferred_to_extension ? (
        <>
          <span className="tabular-nums">{call.transferred_to_extension}</span>
          {call.transfer_warm && <span className="ml-1 text-muted-foreground">(warm)</span>}
        </>
      ) : (
        "—"
      ),
    },
    // Each try at putting the caller through, on a line of its own. Calls from before they were recorded have none.
    ...(transfers ? [{ label: "Transfer", value: transfers, wide: true }] : []),
    {
      label: "Callback number",
      value: call.callback_number ? <PhoneNumber value={call.callback_number} /> : "—",
      mono: Boolean(call.callback_number),
    },
    ...(call.end_reason ? [{ label: "How it ended", value: describeEndReason(call.end_reason) }] : []),
    // Why it looks like spam (issue #35).
    ...(call.spam_reason ? [{ label: "Likely spam", value: SPAM_REASONS[call.spam_reason] ?? humanize(call.spam_reason), wide: true }] : []),
    // What the phone system sent and who it matched on the staff list (issue #28); not on calls from before.
    ...(call.staff_match
      ? [
          { label: "Caller ID received", value: callerIdReceived(call.caller_id, call.caller_id_name) ?? "—", mono: true },
          { label: "Staff", value: staffMatchDetail(call.staff_match, call.staff_match_names, call.staff_match_rule) },
        ]
      : []),
    // Why the caller needed attention: frustrated or stuck (issue #42).
    ...(call.needs_attention
      ? [{ label: "Why it needed attention", value: call.attention_reason || "The caller seemed frustrated", wide: true }]
      : []),
    // A caller ringing back a colleague's missed call (#58).
    ...(call.return_call ? [{ label: "Return call", value: returnCallLine(call.return_call), wide: true }] : []),
    // What the caller said when they tried to get the instructions out of the receptionist (issue #7).
    ...(call.security_flags?.length
      ? [{ label: "Asked for instructions", value: <AskedForInstructions flags={call.security_flags} />, wide: true }]
      : []),
  ];

  const spoken = spokenBadge(call.languages);

  const summary = (
    <DetailSection title="AI summary">
      {call.ai_summary ? (
        <p className="leading-relaxed whitespace-pre-line">{call.ai_summary}</p>
      ) : (
        <p className="text-muted-foreground">No summary was generated for this call.</p>
      )}
      {phone && spoken && <p className="text-sm text-muted-foreground">{spoken}</p>}
    </DetailSection>
  );
  const meeting = call.meeting && <MeetingSection meeting={call.meeting} zone={zone} />;
  const actions = actionItems.length > 0 && (
    <DetailSection title="Action items">
      <ul className="list-disc space-y-1 pl-5">
        {actionItems.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </DetailSection>
  );
  const message = call.voicemail_message && (
    <DetailSection title="Message left">
      <blockquote className="rounded-lg border border-tone-warning-border bg-tone-warning-bg px-3 py-2 leading-relaxed whitespace-pre-line text-tone-warning-fg">
        {call.voicemail_message}
      </blockquote>
    </DetailSection>
  );
  const transcript = call.transcripts_hidden ? (
    <p className="text-muted-foreground">{TRANSCRIPT_HIDDEN}</p>
  ) : call.transcripts.length ? (
    <ol className="space-y-3">
      {call.transcripts.map((turn, i) => (
        <TranscriptTurn key={i} turn={turn} receptionist={call.receptionist_name} onSeek={seek} />
      ))}
    </ol>
  ) : (
    <p className="text-muted-foreground">No transcript was recorded.</p>
  );
  const details = (
    <dl className="flex flex-wrap gap-x-6 gap-y-3 rounded-lg border p-3">
      {meta.map((item) => (
        <div
          key={item.label}
          // Two to a row on a phone, three from sm; a nowrap number keeps its own width, so the gap always separates it.
          className={cn(
            "basis-[calc(50%-0.75rem)] sm:basis-[calc(33.333%-1rem)] grow",
            item.mono ? "min-w-fit" : "min-w-0",
            item.wide && "basis-full",
          )}
        >
          <dt className="text-xs text-muted-foreground">{item.label}</dt>
          <dd className={cn("mt-0.5 font-medium wrap-break-word", item.mono && "tabular-nums")}>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
  const deliveries = (
    <div className="space-y-2">
      <DeliveryHistory callId={call.id} zone={zone} />
      {can(user, "audit.view") && (
        <Link to={`/audit?call=${call.id}`} className="inline-block text-sm font-medium underline underline-offset-4">
          See in the Audit log
        </Link>
      )}
    </div>
  );
  const appointments = <CallAppointments callId={call.id} callUuid={call.call_uuid} tenantId={call.tenant_id} />;

  if (phone) {
    const canMark = can(user, "calls.mark_returned") && call.disposition === "voicemail";
    const dial = callBackNumber(call);
    const hasBar = dial !== null || canMark;
    return (
      <>
        <SheetHeader className="gap-1 border-b pe-12">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <SheetTitle tabIndex={-1} className="text-lg font-semibold wrap-break-word">{call.caller_name || "Unknown caller"}</SheetTitle>
            <DispositionBadge value={call.disposition} />
            {call.is_test && <TestBadge />}
            {call.kind === "meeting" && <MeetingBadge />}
            {call.flagged && <FlaggedBadge />}
            {call.spam_reason && <SpamBadge />}
            {call.needs_attention && <NeedsAttentionBadge />}
          </div>
          <SheetDescription className="wrap-break-word">{subtitle}</SheetDescription>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-2">
            <CopyLinkButton />
            <ResendSummaryButton callId={call.id} />
            <ShareCallButton callId={call.id} />
            <BlockCallerButton call={call} />
            {call.disposition === "voicemail" && call.returned_at && (
              <span className="inline-flex items-center gap-1 text-sm font-medium text-tone-success-fg">
                <span>Returned</span>
                <span aria-hidden="true">✓</span>
              </span>
            )}
          </div>
        </SheetHeader>

        <div
          tabIndex={0}
          role="region"
          aria-label="Call details"
          className={cn("min-h-0 flex-1 space-y-6 overflow-y-auto p-4", !hasBar && "pb-[calc(1rem+env(safe-area-inset-bottom))]")}
        >
          {message}
          {summary}
          {meeting}
          {recording}
          {actions}
          <details>
            <summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold">Transcript</summary>
            <div className="pt-2">{transcript}</div>
          </details>
          {details}
          {appointments}
          {deliveries}
        </div>

        {hasBar && (
          <div className="flex gap-2 border-t bg-card p-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
            {dial !== null && (
              <Button asChild className="h-12 flex-1">
                <a href={`tel:${dial}`}>Call back</a>
              </Button>
            )}
            {canMark && <MarkReturnedBar call={call} />}
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <SheetHeader className="gap-1 border-b pr-12">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <SheetTitle tabIndex={-1} className="text-lg font-semibold wrap-break-word">{call.caller_name || "Unknown caller"}</SheetTitle>
          <DispositionBadge value={call.disposition} />
          {call.is_test && <TestBadge />}
            {call.kind === "meeting" && <MeetingBadge />}
          {call.flagged && <FlaggedBadge />}
          {call.spam_reason && <SpamBadge />}
          {call.needs_attention && <NeedsAttentionBadge />}
          {spoken && <SpokenBadge text={spoken} />}
        </div>
        <SheetDescription className="wrap-break-word">{subtitle}</SheetDescription>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-2">
          <CopyLinkButton />
          <ResendSummaryButton callId={call.id} />
          <ShareCallButton callId={call.id} />
          <BlockCallerButton call={call} />
          {call.disposition === "voicemail" && <ReturnedControl call={call} />}
        </div>
      </SheetHeader>

      {/* Focusable so keyboard users can scroll a long transcript. */}
      <div
        tabIndex={0}
        role="region"
        aria-label="Call details"
        className="min-h-0 flex-1 space-y-6 overflow-y-auto p-4"
      >
        {details}

        {summary}

        {meeting}

        {recording}

        {actions}

        {appointments}

        {message}

        <DetailSection title="Transcript">{transcript}</DetailSection>

        {deliveries}
      </div>
    </>
  );
}

/** What the call's recording says: a player to those who may listen, or why there is none. Nothing for a call that
 * carries no word about one. */
function RecordingSection({
  call,
  recording,
  canListen,
  can: allowed,
  audioRef,
}: {
  call: CallLogDetail;
  recording: CallRecording;
  canListen: boolean;
  can: { download: boolean; delete: boolean };
  audioRef: RefObject<HTMLAudioElement | null>;
}) {
  if (recording.state === "not_recorded") {
    return (
      <DetailSection title="Recording" headingId="recording-heading">
        <p className="text-muted-foreground">
          Not recorded{recording.reason ? `: ${recording.reason}` : ""}
        </p>
      </DetailSection>
    );
  }
  return (
    <DetailSection title="Recording" headingId="recording-heading">
      {canListen && recording.seconds !== null ? (
        <RecordingPlayer callId={call.id} seconds={recording.seconds} can={allowed} audioRef={audioRef} />
      ) : (
        <>
          <p className="text-muted-foreground">This call was recorded. You don't have access to listen to it.</p>
          {(allowed.download || allowed.delete) && (
            <RecordingActions callId={call.id} can={allowed} />
          )}
        </>
      )}
      {/* Kept, with a word about it (e.g. it stopped at the longest allowed, "too long"). */}
      {recording.reason && <p className="text-muted-foreground">Note: {recording.reason}</p>}
    </DetailSection>
  );
}

function DetailSection({ title, children, headingId }: { title: string; children: ReactNode; headingId?: string }) {
  return (
    <section className="space-y-2">
      <h3
        id={headingId}
        // A heading focus can be sent to (after a delete) says so with the app's usual ring.
        tabIndex={headingId ? -1 : undefined}
        className={cn("text-sm font-semibold", headingId && "rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50")}
      >
        {title}
      </h3>
      {children}
    </section>
  );
}

/** A call that became a meeting (#57): who asked and when, how each person got on, and how it ended. */
function MeetingSection({ meeting, zone }: { meeting: MeetingRecord; zone: string | undefined }) {
  const notes = meetingNotesLine(meeting, zone);
  const email = meeting.notes ? meetingEmailLine(meeting) : null;
  return (
    <DetailSection title="Meeting">
      <p>
        Asked for by {meeting.asked_by} at {formatTime(meeting.started_at, zone)}
      </p>
      <ul className="divide-y rounded-lg border">
        {meeting.people.map((person, index) => (
          <li key={index} className="px-3 py-2">
            <span className="block wrap-break-word">
              <span className="font-medium">{person.label}</span>
              <span className="text-muted-foreground"> · {meetingPersonKind(person)}</span>
            </span>
            <span className="block text-sm text-muted-foreground wrap-break-word">{meetingPersonLine(person, meeting, zone)}</span>
          </li>
        ))}
      </ul>
      <p className="text-sm text-muted-foreground">{meetingEndLine(meeting)}</p>
      {notes && <p className="text-sm text-muted-foreground">{notes}</p>}
      {email && <p className="text-sm text-muted-foreground">{email}</p>}
    </DetailSection>
  );
}

/** The caller's words when they asked for the instructions, with when they said them. */
function AskedForInstructions({ flags }: { flags: SecurityFlag[] }) {
  const said = flags.filter((flag) => flag.text);
  if (!said.length) return <>The call summary noticed the caller trying to get the receptionist's instructions.</>;
  return (
    <ul className="space-y-1">
      {said.map((flag, index) => (
        <li key={index} className="wrap-break-word">
          {flag.timestamp_ms !== null && (
            <span className="mr-1.5 text-muted-foreground tabular-nums">{formatClock(flag.timestamp_ms / 1000)}</span>
          )}
          “{flag.text}”
        </li>
      ))}
    </ul>
  );
}

/** One turn of the transcript. The receptionist speaks under the organisation's name for it ("Keeva"). */
function TranscriptTurn({
  turn,
  receptionist,
  onSeek,
}: {
  turn: TranscriptEntry;
  receptionist: string | null;
  /** With a recording to play: the time becomes a button that plays from here. */
  onSeek?: (ms: number) => void;
}) {
  const ai = turn.speaker === "ai";
  const who = ai ? receptionist?.trim() || "Receptionist" : "Caller";
  const time = formatClock(turn.timestamp_ms / 1000);
  return (
    <li className={cn("flex", ai ? "justify-start" : "justify-end")}>
      <div className={cn("max-w-[85%] min-w-0 rounded-lg px-3 py-2", ai ? "bg-muted" : "bg-primary/10")}>
        <p className="mb-0.5 text-xs font-medium text-muted-foreground">
          {who} ·{" "}
          {onSeek ? (
            <button
              type="button"
              className="rounded-sm underline underline-offset-2 hover:text-foreground"
              aria-label={`Play from ${time}, ${who}`}
              onClick={() => onSeek(turn.timestamp_ms)}
            >
              {time}
            </button>
          ) : (
            time
          )}
        </p>
        <p dir="auto" className="leading-relaxed whitespace-pre-wrap wrap-break-word">{turn.text}</p>
      </div>
    </li>
  );
}

/** The action bar's second button on a phone: marks the message returned (with the toast and Undo), or puts it back. */
function MarkReturnedBar({ call }: { call: CallLogDetail }) {
  const queryClient = useQueryClient();
  const markWithUndo = useMarkReturned();
  const returned = Boolean(call.returned_at);
  const [pending, setPending] = useState(false);
  const press = async () => {
    setPending(true);
    try {
      if (returned) {
        await markReturned(call.id, false, call.tenant_id);
        void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
        await queryClient.invalidateQueries({ queryKey: callLogKeys.all });
      } else {
        await markWithUndo(call); // shows its own error toast
      }
    } catch {
      if (returned) toast.error("Couldn't mark it as waiting. Try again.");
    } finally {
      setPending(false);
    }
  };
  return (
    <Button type="button" variant="outline" className="h-12 flex-1" disabled={pending} onClick={() => void press()}>
      {returned ? "Mark as waiting" : "Mark returned"}
    </Button>
  );
}

/**
 * Whether someone has rung the caller back about their message. People with calls.mark_returned mark it, or undo it
 * (it is reversible, so there is no confirmation); everyone else sees the state only. Focus stays on the control.
 */
function ReturnedControl({ call }: { call: CallLogDetail }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const id = useId();
  const returned = Boolean(call.returned_at);
  const control = useRef<HTMLButtonElement>(null);
  const keepFocus = useRef(false);
  const toggle = useMutation({
    mutationFn: (next: boolean) => markReturned(call.id, next, call.tenant_id),
    onSuccess: async () => {
      keepFocus.current = true;
      void queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
      // Pending until this call (and the messages list) have refreshed, so the button can't be pressed twice.
      await queryClient.invalidateQueries({ queryKey: callLogKeys.all });
    },
  });
  // The button swaps when the call comes back changed; put focus on the new one.
  useEffect(() => {
    if (!keepFocus.current) return;
    keepFocus.current = false;
    control.current?.focus();
  }, [returned]);

  const canChange = can(user, "calls.mark_returned");
  if (returned) {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm">
        <span className="inline-flex items-center gap-1 font-medium text-tone-success-fg">
          <span id={`${id}-state`}>Returned</span>
          <span aria-hidden="true">✓</span>
        </span>
        {canChange && (
          <>
            <span aria-hidden="true" className="text-muted-foreground">·</span>
            <Button
              ref={control}
              type="button"
              variant="link"
              size="sm"
              className="px-1"
              aria-describedby={`${id}-state`}
              disabled={toggle.isPending}
              onClick={() => toggle.mutate(false)}
            >
              Undo
            </Button>
          </>
        )}
      </span>
    );
  }
  if (!canChange) return null;
  return (
    <Button
      ref={control}
      type="button"
      variant="outline"
      size="sm"
      disabled={toggle.isPending}
      onClick={() => toggle.mutate(true)}
    >
      Mark as returned
    </Button>
  );
}

/**
 * Emails this call's summary to the organisation's recipient again, whatever its email trigger says: calls.resend_email. The outcome is announced here too, because toasts sit outside the modal.
 */
function ResendSummaryButton({ callId }: { callId: number }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const [announcement, setAnnouncement] = useState("");
  const resend = useMutation({
    mutationFn: () => resendSummary(callId),
    meta: { handlesErrors: true },
    onSuccess: ({ to }) => {
      toast.success(`Summary sent to ${to}`);
      setAnnouncement(`Summary sent to ${to}`);
    },
    onError: (error) => {
      const message = errorMessage(error);
      toast.error(message);
      setAnnouncement(message);
    },
    // A failed send writes a line too.
    onSettled: () => queryClient.invalidateQueries({ queryKey: callLogKeys.deliveries(callId) }),
  });
  if (!can(user, "calls.resend_email")) return null;
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        disabled={resend.isPending}
        onClick={() => {
          setAnnouncement("");
          resend.mutate();
        }}
      >
        {resend.isPending ? (
          <Spinner data-icon="inline-start" aria-hidden="true" />
        ) : (
          <MailIcon data-icon="inline-start" aria-hidden="true" />
        )}
        Resend summary email
      </Button>
      <span role="status" className="sr-only">
        {announcement}
      </span>
    </>
  );
}

/** Opens the dialog that emails this call to members of its organisation: calls.resend_email, as the API asks. */
function ShareCallButton({ callId }: { callId: number }) {
  const user = useUser();
  const [open, setOpen] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  if (!can(user, "calls.resend_email")) return null;
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          setAnnouncement("");
          setOpen(true);
        }}
      >
        <UsersIcon data-icon="inline-start" aria-hidden="true" />
        Email to a member
      </Button>
      {open && <ShareCallDialog callId={callId} open={open} onOpenChange={setOpen} onSent={setAnnouncement} />}
      <span role="status" className="sr-only">
        {announcement}
      </span>
    </>
  );
}

function CopyLinkButton() {
  const location = useLocation();
  const href = useHref({ pathname: location.pathname, search: location.search });
  // Toasts sit outside the modal, which hides them from screen readers; announce here as well.
  const [announcement, setAnnouncement] = useState("");

  const copy = async () => {
    const url = new URL(href, window.location.origin).href;
    try {
      if (!navigator.clipboard) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(url);
      toast.success("Link copied");
      setAnnouncement("Link copied");
    } catch {
      toast.error("Couldn't copy the link. Copy it from the address bar instead.");
      setAnnouncement("Couldn't copy the link.");
    }
  };

  return (
    <>
      <Button variant="outline" size="sm" onClick={() => void copy()}>
        <LinkIcon data-icon="inline-start" aria-hidden="true" />
        Copy link
      </Button>
      <span role="status" className="sr-only">
        {announcement}
      </span>
    </>
  );
}
