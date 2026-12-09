// The dashboard's setup reminder: for admins, and the super admin on that organisation's dashboard, until the
// organisation's required steps are done. "Hide for now" hides it in this browser only; Setup stays in Settings.
import { useQuery } from "@tanstack/react-query";
import { useState, type MouseEvent } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";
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
  const phoneButton = useIsMobile() ? "min-h-11" : undefined;
  const [hidden, setHidden] = useState(() => readHidden(tenantId));
  const setup = useQuery({ ...setupQuery(tenantId), enabled: !hidden });
  if (hidden || !setup.data) return null;
  const { required_done: done, required_total: total } = setup.data;
  if (done >= total) return null;

  const hide = (event: MouseEvent<HTMLButtonElement>) => {
    rememberHidden(tenantId);
    // The button goes with the banner: put focus on the page rather than lose it.
    document.getElementById("main")?.focus({ preventScroll: true });
    toast("Setup reminder hidden in this browser. Setup is always in Settings.");
    // The banner fades out first, then the page closes the gap in one step, rather than everything below jumping
    // up at once. Straight away where the browser can't animate it, or under reduced motion.
    const banner = event.currentTarget.closest("section");
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (!banner?.animate || still) return setHidden(true);
    banner.inert = true;
    banner
      .animate([{ opacity: 1 }, { opacity: 0 }], { duration: 150, easing: "ease-out", fill: "forwards" })
      .finished.then(() => setHidden(true), () => setHidden(true));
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
      <Button variant="ghost" size="sm" className={phoneButton} onClick={hide}>
        Hide for now
      </Button>
    </section>
  );
}
