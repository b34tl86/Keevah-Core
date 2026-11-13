import { useQuery } from "@tanstack/react-query";
import { TriangleAlertIcon } from "lucide-react";
import { useId, useState } from "react";
import { cn } from "cn";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, pluralize } from "@/lib/format";
import { twoStepQuery, type TwoStepStatus } from "./api";
import { ConfirmWithCodeDialog } from "./ConfirmWithCodeDialog";
import { TwoStepSetupDialog } from "./TwoStepSetupDialog";

export function TwoStepSection() {
  const status = useQuery(twoStepQuery());
  const [setupOpen, setSetupOpen] = useState(false);
  const [turnOffOpen, setTurnOffOpen] = useState(false);
  const [newCodesOpen, setNewCodesOpen] = useState(false);
  const off = status.isSuccess && !status.data.enabled;

  return (
    <Section
      id="two-step"
      title="Two-step sign-in"
      info={
        <>
          <p>A code from your phone as well as your password, so a stolen password alone can&apos;t get into your account.</p>
          {off && (
            <p className="mt-2">
              When it&apos;s on, you enter a code from an authenticator app (like Google Authenticator, Microsoft
              Authenticator or 1Password) after your password.
            </p>
          )}
        </>
      }
    >
      {status.isError ? (
        <ErrorState
          error={status.error}
          title="Couldn't load your two-step sign-in"
          onRetry={() => void status.refetch()}
        />
      ) : status.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-8 w-24" />
        </div>
      ) : status.data.enabled ? (
        <TwoStepOn
          status={status.data}
          onNewCodes={() => setNewCodesOpen(true)}
          onTurnOff={() => setTurnOffOpen(true)}
        />
      ) : (
        <TwoStepOff required={status.data.required} onSetUp={() => setSetupOpen(true)} />
      )}

      {/* Outside the branches, so a dialog stays open while the status behind it changes. */}
      <TwoStepSetupDialog open={setupOpen} onOpenChange={setSetupOpen} />
      <ConfirmWithCodeDialog purpose="turn-off" open={turnOffOpen} onOpenChange={setTurnOffOpen} />
      <ConfirmWithCodeDialog purpose="new-codes" open={newCodesOpen} onOpenChange={setNewCodesOpen} />
    </Section>
  );
}

function StateWord({ on, children }: { on: boolean; children: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 font-medium">
      <span
        aria-hidden="true"
        className={cn("size-2 shrink-0 rounded-full", on ? "bg-tone-success-fg" : "border border-muted-foreground")}
      />
      {children}
    </span>
  );
}

function TwoStepOff({ required, onSetUp }: { required: boolean; onSetUp: () => void }) {
  return (
    <div className="space-y-4">
      {/* What it is, when it's on, sits behind the title's "?". */}
      <p className="max-w-prose text-sm">
        <StateWord on={false}>Off.</StateWord>
      </p>
      {required && (
        <Alert role="status" className="max-w-prose">
          <TriangleAlertIcon aria-hidden="true" />
          <AlertDescription>
            The sign-in policy requires two-step sign-in for your role. Set it up now: you&apos;ll be signed out soon
            and asked to set it up at your next sign-in.
          </AlertDescription>
        </Alert>
      )}
      <Button onClick={onSetUp}>Set up</Button>
    </div>
  );
}

function TwoStepOn({
  status,
  onNewCodes,
  onTurnOff,
}: {
  status: TwoStepStatus;
  onNewCodes: () => void;
  onTurnOff: () => void;
}) {
  const reasonId = useId();
  const left = status.recovery_codes_remaining;
  return (
    <div className="space-y-4">
      <div className="space-y-1 text-sm">
        <p>
          <StateWord on>{status.enrolled_at ? `On since ${formatDate(status.enrolled_at)}.` : "On."}</StateWord>
        </p>
        <p className="text-muted-foreground tabular-nums">{pluralize(left, "recovery code")} left.</p>
      </div>
      {left <= 2 && (
        <Alert role="status" className="max-w-prose">
          <TriangleAlertIcon aria-hidden="true" />
          <AlertDescription>
            {left === 0
              ? "You have no recovery codes left. If you lose your phone, you won't be able to sign in. Make new codes now."
              : `You have only ${pluralize(left, "recovery code")} left. Make new codes so you can still sign in if you lose your phone.`}
          </AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Button variant="outline" onClick={onNewCodes}>
          New recovery codes
        </Button>
        <Button
          variant="outline"
          disabled={status.required}
          aria-describedby={status.required ? reasonId : undefined}
          onClick={onTurnOff}
        >
          Turn off
        </Button>
        {status.required && (
          <p id={reasonId} className="text-sm text-muted-foreground">
            Required for your role by the sign-in policy.
          </p>
        )}
      </div>
    </div>
  );
}
