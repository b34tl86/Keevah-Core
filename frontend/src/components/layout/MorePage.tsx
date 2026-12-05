// The phone's More page: every nav item the tabs leave out, grouped like the sidebar.
import { ChevronRightIcon } from "lucide-react";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { moreItems } from "./nav";

export function MorePage() {
  const groups = moreItems(useUser());
  return (
    <div>
      <h1 className="mb-4 text-2xl font-semibold tracking-tight">More</h1>
      <div className="divide-y rounded-md border bg-card">
        {groups.map((group) => (
          <section key={group.label} aria-labelledby={`more-${group.label}`} className="py-2">
            <h2 id={`more-${group.label}`} className="px-4 py-2 text-xs font-semibold tracking-[0.08em] uppercase">
              {group.label}
            </h2>
            <ul>
              {group.items.map((item) => (
                <li key={item.to}>
                  <Link to={item.to} className="flex h-[52px] items-center gap-3 px-4 text-sm text-muted-foreground active:bg-muted">
                    <item.icon className="size-4" aria-hidden="true" />
                    <span className="flex-1">{item.label}</span>
                    <ChevronRightIcon className="size-4 rtl:rotate-180" aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
