import { Link } from "react-router";
import { cn } from "cn";
import { setHomeView } from "./home-view";

/** Reception | Dashboard: the two views of the same organisation. The one opened last is where "/" starts next time. */
export function ViewSwitch({ current }: { current: "reception" | "dashboard" }) {
  const item = "px-3.5 py-1.5 text-sm font-semibold";
  const on = "bg-foreground text-background";
  const off = "text-muted-foreground hover:text-foreground";
  return (
    <nav aria-label="View" className="flex overflow-hidden rounded-md border">
      <Link
        to="/reception"
        aria-current={current === "reception" ? "page" : undefined}
        className={cn(item, current === "reception" ? on : off)}
      >
        Reception
      </Link>
      <Link
        to="/"
        onClick={() => setHomeView("dashboard")}
        aria-current={current === "dashboard" ? "page" : undefined}
        className={cn(item, current === "dashboard" ? on : off)}
      >
        Dashboard
      </Link>
    </nav>
  );
}
