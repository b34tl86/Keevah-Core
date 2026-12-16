import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { cn } from "cn";
import { Card } from "@/components/ui/card";
import { formatDateTime, pluralize } from "@/lib/format";
import { activityQuery, sessionsQuery, twoStepQuery } from "./api";

function Tile({ href, label, value, detail, attention }: {
  href: string;
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  /** Something the person should look at: the tile gets a warning edge, and the words say why. */
  attention?: boolean;
}) {
  return (
    <a
      href={href}
      className="rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <Card
        className={cn(
          "h-full gap-1 px-(--card-spacing) py-3.5 transition-colors hover:bg-muted/40",
          attention && "border-tone-warning-fg/60",
        )}
      >
        <span className="text-sm text-muted-foreground">{label}</span>
        <span className="font-semibold text-foreground">{value}</span>
        {detail && <span className="truncate text-sm text-muted-foreground">{detail}</span>}
      </Card>
    </a>
  );
}

/**
 * The top of My account: three answers at a glance, each linking to the section that changes it. They read the
 * same queries as the sections below, so nothing extra is fetched. While one loads or fails the tile says "—",
 * and the section itself shows the real state or the error.
 */
export function AccountSummary() {
  const twoStep = useQuery(twoStepQuery());
  const sessions = useQuery(sessionsQuery());
  const activity = useQuery(activityQuery());

  const twoStepOff = twoStep.isSuccess && !twoStep.data.enabled;
  const lastSignIn = activity.data?.find((entry) => entry.action === "auth.login" && entry.outcome === "success");

  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <Tile
        href="#two-step"
        label="Two-step sign-in"
        value={twoStep.isSuccess ? (twoStep.data.enabled ? "On" : "Off") : "—"}
        detail={twoStepOff ? "Set it up so a stolen password isn't enough" : undefined}
        attention={twoStepOff}
      />
      <Tile
        href="#devices"
        label="Signed-in devices"
        value={sessions.isSuccess ? pluralize(sessions.data.length, "device") : "—"}
        detail={sessions.isSuccess ? sessions.data.find((s) => s.current)?.device ?? undefined : undefined}
      />
      <Tile
        href="#activity"
        label="Last sign-in"
        value={lastSignIn ? formatDateTime(lastSignIn.at) : "—"}
        detail={lastSignIn?.device ?? undefined}
      />
    </div>
  );
}
