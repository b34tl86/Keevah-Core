// The phone's bottom tab bar: Dashboard, Calls, Messages and More, on the sign panel.
import { EllipsisIcon, LayoutDashboardIcon, ListIcon, MessageSquareIcon, type LucideIcon } from "lucide-react";
import { NavLink } from "react-router";
import { useUser } from "@/auth/auth";
import { badgeText, useMessagesTotal } from "@/features/messages/use-messages-total";
import { useIsMobile } from "@/hooks/use-mobile";
import { phoneTabs, type PhoneTab } from "./nav";

const ICONS: Record<PhoneTab["label"], LucideIcon> = {
  Dashboard: LayoutDashboardIcon,
  Calls: ListIcon,
  Messages: MessageSquareIcon,
  More: EllipsisIcon,
};

function MessagesBadge() {
  const total = useMessagesTotal();
  if (!total) return null;
  return (
    <span className="absolute start-1/2 top-1.5 ms-1.5 min-w-4 rounded-full bg-wayfinding px-1 text-center text-[10px] leading-4 font-semibold text-board-head">
      {badgeText(total)}
    </span>
  );
}

export function PhoneTabBar() {
  const user = useUser();
  const isMobile = useIsMobile();
  if (!isMobile) return null;
  const tabs = phoneTabs(user);
  return (
    <nav
      aria-label="Main"
      className="h-[calc(64px+env(safe-area-inset-bottom))] bg-sidebar pb-[env(safe-area-inset-bottom)] text-sidebar-foreground"
    >
      <ul className="grid h-16" style={{ gridTemplateColumns: `repeat(${tabs.length}, minmax(0, 1fr))` }}>
        {tabs.map((tab) => {
          const Icon = ICONS[tab.label];
          return (
            <li key={tab.to} className="min-w-0">
              <NavLink
                to={tab.to}
                end={tab.end}
                className={({ isActive }) =>
                  `relative flex h-full min-h-11 flex-col items-center justify-center gap-1 text-xs ${
                    isActive
                      ? "bg-sidebar-accent font-semibold text-white shadow-[inset_0_3px_0_var(--wayfinding)]"
                      : "text-sidebar-muted-foreground"
                  }`
                }
              >
                <Icon className="size-5" aria-hidden="true" />
                <span>{tab.label}</span>
                {tab.label === "Messages" && <MessagesBadge />}
              </NavLink>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
