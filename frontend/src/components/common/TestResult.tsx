import type { LucideIcon } from "lucide-react";
import { CircleCheckIcon, CircleXIcon, ClockIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "cn";
import { errorMessage, isStatus } from "@/lib/errors";
import { TONE_CLASSES, type Tone } from "@/lib/status";

export interface TestOutcome {
  ok: boolean;
  detail: string;
}

/** The parts of a test's useMutation() result this needs, so any test mutation fits. */
interface TestState {
  status: "idle" | "pending" | "success" | "error";
  data?: TestOutcome;
  error: Error | null;
}

/**
 * The result of a "Test …" button (PBX connection, test email). Always mounted, so screen readers
 * announce the result when it arrives.
 */
export function TestResult({
  test,
  pending,
  success,
  failure,
}: {
  test: TestState;
  /** Read out while the test runs, e.g. "Connecting to the PBX…". */
  pending: string;
  /** Shown when it worked; defaults to the server's own message. */
  success?: string;
  /** Put before the server's reason when it didn't work, e.g. "Connection failed". */
  failure: string;
}) {
  let content: ReactNode = null;
  if (test.status === "pending") {
    content = <span className="sr-only">{pending}</span>;
  } else if (test.status === "success" && test.data) {
    const { ok, detail } = test.data;
    content = ok ? (
      <ResultLine tone="success" icon={CircleCheckIcon}>
        {success ?? detail}
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        {detail ? `${failure}: ${detail}` : `${failure}.`}
      </ResultLine>
    );
  } else if (test.status === "error") {
    content = isStatus(test.error, 429) ? (
      <ResultLine tone="warning" icon={ClockIcon}>
        Too many tests. Wait a minute and try again.
      </ResultLine>
    ) : (
      <ResultLine tone="danger" icon={CircleXIcon}>
        Couldn't run the test: {errorMessage(test.error)}
      </ResultLine>
    );
  }
  return <div role="status">{content}</div>;
}

function ResultLine({ tone, icon: Icon, children }: { tone: Tone; icon: LucideIcon; children: ReactNode }) {
  return (
    <p className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-sm", TONE_CLASSES[tone])}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}
