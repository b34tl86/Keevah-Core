// The test call on Setup: Keevah rings a number or extension through the organisation's own phone line, and the
// call then runs exactly as a caller's would. The card follows it live (Ringing → Answered → Talking to … →
// Finished), asking every 2 s while it's under way and never once it has ended or the page is left.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { Section } from "@/components/common/Section";
import { Button } from "@/components/ui/button";
import { FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { formatDateTimeWithZone } from "@/lib/format";
import { possessive } from "@/lib/wording";
import type { TestCall, TestCallStatus } from "@/types/api";
import { isActive, setupApi, setupKeys, testCallQuery, testCallsQuery } from "./api";

// The API's own rule and words (backend/services/test_calls.py): "+" and 2 to 20 digits.
const TARGET = /^\+?[0-9]{2,20}$/;
const BAD_TARGET = "Enter a number or extension: 2 to 20 digits, with a + in front if needed.";
const NO_TARGET = "Enter the number or extension to ring.";
// What each role may ring, said before the API has to refuse anything.
const ANY_NUMBER = "An extension, like 201, or a full number, like +971501234567.";
const LOCAL_NUMBERS =
  "An extension, like 201, or a UAE number, like 0501234567 or +971501234567. The platform operator can ring others.";
/** The API's refusals of the number itself (backend/services/test_calls.py), shown on the field like BAD_TARGET. */
const REFUSED_NUMBER: Array<[status: number, message: string]> = [
  [403, "Ask the platform operator to ring this number."], // an admin, and not an extension or a UAE number
  [422, "Test calls can't ring emergency numbers."], // whoever asks
];
/** How people write numbers ("+971 50-123 4567"); none of it is dialled. */
const SEPARATORS = /[\s\-().]/g;

type Tone = "progress" | "success" | "warning" | "danger";
const DOT: Record<Tone, string> = {
  progress: "bg-tone-info-fg",
  success: "bg-tone-success-fg",
  warning: "bg-tone-warning-fg",
  danger: "bg-tone-danger-fg",
};
const WORD: Record<Tone, string> = {
  progress: "text-foreground",
  success: "text-tone-success-fg",
  warning: "text-tone-warning-fg",
  danger: "text-tone-danger-fg",
};

function describe(test: TestCall, receptionist: string): { word: string; tone: Tone } {
  const states: Record<TestCallStatus, { word: string; tone: Tone }> = {
    checking: { word: "Checking the line…", tone: "progress" },
    ringing: { word: `Ringing ${test.target}…`, tone: "progress" },
    answered: { word: "Answered", tone: "progress" },
    talking: { word: `Talking to ${receptionist}`, tone: "progress" },
    finished: { word: "Finished", tone: "success" },
    no_answer: { word: "No answer", tone: "warning" },
    failed: { word: "Couldn't place the call", tone: "danger" },
  };
  return states[test.status] ?? { word: test.status, tone: "progress" };
}

/** How far along the four steps a test is (0: not ringing yet). */
const REACHED: Partial<Record<TestCallStatus, number>> = { ringing: 1, answered: 2, talking: 3, finished: 4 };

export function TestCallCard({
  tenantId,
  organisation,
  receptionist,
  isSuper,
}: {
  tenantId: number;
  organisation: string;
  /** The receptionist's name, or "the receptionist". */
  receptionist: string;
  /** A super admin may ring any number; an admin, extensions and UAE numbers (the API decides). */
  isSuper: boolean;
}) {
  const queryClient = useQueryClient();
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [target, setTarget] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  /**
   * The last request's error. A 409 ("already in progress") is tied to the test it reveals (`testId`), and shows
   * while that test runs; any error goes once the card starts following a test it didn't cause.
   */
  const [requestError, setRequestError] = useState<{ message: string; status: number | null; testId: number | null } | null>(
    null,
  );
  /** The test this card follows to the end: one started here, or one found under way. */
  const [followId, setFollowId] = useState<number | null>(null);

  const recent = useQuery(testCallsQuery(tenantId));
  const latest = recent.data?.[0];
  const followed = useQuery({
    ...testCallQuery(tenantId, followId ?? 0),
    enabled: followId !== null,
    // A test picked up from the list starts from what the list says, so a failed first request keeps it followed.
    initialData: () => (latest && latest.id === followId ? latest : undefined),
  });
  // A test that has gone (an organisation's history cleared) is no longer followed; the list says what's left.
  const gone = isStatus(followed.error, 404);
  const following = followId !== null && !gone;
  // One under way that this card isn't already following (the page opened mid-test, or another tab or admin
  // started it, which a 409 reveals): follow it from here to the end.
  if (latest && isActive(latest) && latest.id !== followId && !(following && isActive(followed.data))) {
    setFollowId(latest.id);
    // The 409 that revealed this test explains it, so it stays (tied to it); any other error is old news.
    if (requestError?.status === 409 && requestError.testId === null) setRequestError({ ...requestError, testId: latest.id });
    else if (requestError) setRequestError(null);
  }
  const test = (following ? followed.data : undefined) ?? latest ?? null;
  const active = isActive(test);
  const followedStatus = following ? followed.data?.status : undefined;

  useEffect(() => {
    if (gone) void queryClient.invalidateQueries({ queryKey: setupKeys.testCalls(tenantId) });
  }, [gone, queryClient, tenantId]);

  // Once the followed test ends, the checklist may tick "Test call completed" (here and on the dashboard).
  useEffect(() => {
    if (!followedStatus || isActive({ status: followedStatus })) return;
    void queryClient.invalidateQueries({ queryKey: setupKeys.checklist(tenantId) });
    void queryClient.invalidateQueries({ queryKey: setupKeys.testCalls(tenantId) });
  }, [followedStatus, queryClient, tenantId]);

  const start = useMutation({
    mutationFn: (number: string) => setupApi.startTestCall(tenantId, number),
    meta: { handlesErrors: true },
    onSuccess: (created) => {
      queryClient.setQueryData(setupKeys.testCall(tenantId, created.id), created);
      setFollowId(created.id);
      void queryClient.invalidateQueries({ queryKey: setupKeys.testCalls(tenantId) });
    },
    onError: (error) => {
      // One already under way (another admin, another tab): show that one.
      if (isStatus(error, 409)) void queryClient.invalidateQueries({ queryKey: setupKeys.testCalls(tenantId) });
      const badNumber =
        error instanceof ApiError && error.status === 422 && (error.fieldErrors.target || error.message === BAD_TARGET);
      const refusedNumber =
        error instanceof ApiError &&
        REFUSED_NUMBER.some(([status, message]) => error.status === status && error.message === message);
      if (badNumber || refusedNumber) {
        setFieldError(badNumber ? BAD_TARGET : error.message);
        inputRef.current?.focus();
      } else {
        setRequestError({ message: errorMessage(error), status: error instanceof ApiError ? error.status : null, testId: null });
      }
    },
  });
  const busy = start.isPending || active;
  // A 409's alert lasts as long as the test it revealed; the card's other errors, until the next try.
  const shownError =
    requestError && (requestError.testId === null || (requestError.testId === followId && active)) ? requestError.message : null;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return; // one at a time; the button says so with aria-disabled
    const number = target.replace(SEPARATORS, "");
    const problem = !number ? NO_TARGET : TARGET.test(number) ? null : BAD_TARGET;
    setFieldError(problem);
    setRequestError(null);
    if (problem) {
      inputRef.current?.focus();
      return;
    }
    start.mutate(number);
  };

  const helpId = `${id}-help`;
  const errorId = `${id}-error`;
  // The test being followed is announced as it changes; one from an earlier visit is shown quietly, as the last.
  const live = following ? test : null;
  const past = following ? null : test;
  const reached = live ? (REACHED[live.status] ?? 0) : 0;
  const showSteps = live !== null && (active || live.status === "finished");

  return (
    <Section
      id="test-call"
      title="Test call"
      description={`Keevah rings a number or extension through ${possessive(organisation)} own phone line. Once it's answered, the call runs exactly as a caller's would, so you hear what they hear. Test calls aren't counted in usage or on the dashboard, and their summary email always goes out, with a subject starting "[Test call]".`}
    >
      <div className="space-y-5">
        <form onSubmit={onSubmit} noValidate className="space-y-2">
          <FieldLabel htmlFor={`${id}-number`}>Number or extension</FieldLabel>
          <div className="flex flex-wrap items-start gap-2">
            <Input
              ref={inputRef}
              id={`${id}-number`}
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              inputMode="tel"
              autoComplete="off"
              spellCheck={false}
              maxLength={32}
              aria-invalid={!!fieldError}
              aria-describedby={fieldError ? `${errorId} ${helpId}` : helpId}
              className="w-60 max-w-full tabular-nums"
            />
            <Button
              type="submit"
              aria-disabled={busy || undefined}
              className={cn(busy && "cursor-not-allowed opacity-50 hover:bg-primary")}
            >
              {start.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
              Ring this number
            </Button>
          </div>
          <FieldError id={errorId}>{fieldError}</FieldError>
          <FieldDescription id={helpId}>
            {isSuper ? ANY_NUMBER : LOCAL_NUMBERS} One test at a time, up to 5 an hour. Ringing outside numbers needs{" "}
            {possessive(organisation)} phone system to allow it.
          </FieldDescription>
          {shownError && (
            <p role="alert" className="text-sm text-destructive">
              {shownError}
            </p>
          )}
        </form>

        <div className="space-y-3 border-t pt-4">
          {past && (
            <div className="space-y-1 text-sm">
              <p className="text-xs text-muted-foreground tabular-nums">
                Last test, to {past.target}, {formatDateTimeWithZone(past.created_at)}
              </p>
              <TestStatus test={past} receptionist={receptionist} />
            </div>
          )}
          {/* Announced as it changes: each step of the call, then how it ended. */}
          <div role="status" className="space-y-1 text-sm">
            {live && <TestStatus test={live} receptionist={receptionist} />}
          </div>
          {!test && recent.isSuccess && <p className="text-sm text-muted-foreground">No test calls yet.</p>}
          {showSteps && <Steps reached={reached} receptionist={receptionist} />}
        </div>
      </div>
    </Section>
  );
}

/** Where a test is, as a dot and plain words, with the reason when it didn't work and the call once it's in. */
function TestStatus({ test, receptionist }: { test: TestCall; receptionist: string }) {
  const { word, tone } = describe(test, receptionist);
  return (
    <>
      <p className="flex items-center gap-2">
        <span aria-hidden="true" className={cn("size-2 shrink-0 rounded-full", DOT[tone])} />
        <span className={cn("font-semibold", WORD[tone])}>{word}</span>
      </p>
      {test.detail && <p className="pl-4 text-muted-foreground">{test.detail}</p>}
      {test.status === "finished" && test.call_log_id !== null && (
        <p className="pl-4 text-muted-foreground">
          Its transcript and summary are in Call logs, marked Test. <Link
            to={`/call-logs/${test.call_log_id}`}
            className="font-medium text-foreground underline underline-offset-2 hover:no-underline"
          >
            Read the call
          </Link>
        </p>
      )}
    </>
  );
}

/** The four steps a test goes through, as a still trail: passed and current filled, the rest hollow. */
function Steps({ reached, receptionist }: { reached: number; receptionist: string }) {
  const steps = ["Ringing", "Answered", `Talking to ${receptionist}`, "Finished"];
  return (
    <ol aria-label="Test call steps" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
      {steps.map((step, i) => {
        const n = i + 1;
        const done = n <= reached;
        return (
          <li key={step} aria-current={n === reached ? "step" : undefined} className="flex items-center gap-2">
            {i > 0 && (
              <span aria-hidden="true" className="text-muted-foreground/60">
                →
              </span>
            )}
            {/* Keyed by state, so a dot that fills is new and grows in once; the last one pulses when the test
                passes, the one moment in setup worth a beat. */}
            <span
              key={done ? "done" : "to-do"}
              aria-hidden="true"
              className={cn(
                "size-1.5 rounded-full",
                done ? "bg-foreground" : "border border-muted-foreground",
                done && n === reached && (n === steps.length ? "step-passed" : "step-reached"),
              )}
            />
            <span className={cn(done && "text-foreground", n === reached && "font-semibold")}>{step}</span>
          </li>
        );
      })}
    </ol>
  );
}
