// The dashboard's setup reminder: for admins, and the super admin on that organisation's dashboard, until the
// organisation's required steps are done. "Hide for now" hides it in this browser only; Setup stays in Settings.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { setupQuery } from "./api";

const storageKey = (tenantId: number) => `keevah.setup-banner-hidden.${tenantId}`;

// Storage can be blocked (private windows, strict settings): then the banner simply shows, and hiding it lasts
// for this visit.
function readHidden(tenantId: number): boolean {
  try {
    return window.localStorage.getItem(storageKey(tenantId)) === "1";
  } catch {
    return false;
  }
}

function rememberHidden(tenantId: number): void {
  try {
    window.localStorage.setItem(storageKey(tenantId), "1");
  } catch {
    /* hidden for this visit only */
  }
}

/** Key it by organisation: each one's banner is hidden on its own. */
export function SetupBanner({ tenantId, isSuper }: { tenantId: number; isSuper: boolean }) {
  const [hidden, setHidden] = useState(() => readHidden(tenantId));
  const setup = useQuery({ ...setupQuery(tenantId), enabled: !hidden });
  if (hidden || !setup.data) return null;
  const { required_done: done, required_total: total } = setup.data;
  if (done >= total) return null;

  const hide = () => {
    rememberHidden(tenantId);
    setHidden(true);
    // The button goes with the banner: put focus on the page rather than lose it.
    document.getElementById("main")?.focus({ preventScroll: true });
    toast("Setup reminder hidden in this browser. Setup is always in Settings.");
  };

  return (
    <section
      aria-label="Setup"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border bg-card px-4 py-3 text-sm"
    >
      <div className="flex min-w-0 grow basis-72 flex-wrap items-center gap-x-3 gap-y-1.5">
        {/* The steps done, to scale; the link says the same in words. */}
        <span aria-hidden="true" className="flex gap-0.5">
          {Array.from({ length: total }, (_, i) => (
            <span key={i} className={cn("h-2 w-3 rounded-[1px]", i < done ? "bg-foreground/70" : "bg-muted")} />
          ))}
        </span>
        <Link to={isSuper ? `/settings/setup?tenant_id=${tenantId}` : "/settings/setup"} className="font-semibold">
          {`Finish setting up Keevah: ${done} of ${total} done`}
        </Link>
      </div>
      <Button variant="ghost" size="sm" onClick={hide}>
        Hide for now
      </Button>
    </section>
  );
}
