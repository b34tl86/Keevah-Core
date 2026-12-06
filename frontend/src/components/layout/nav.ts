import {
  ActivityIcon,
  CalendarCheckIcon,
  ChartColumnIcon,
  LayoutDashboardIcon,
  ListIcon,
  ScrollTextIcon,
  SlidersHorizontalIcon,
  type LucideIcon,
} from "lucide-react";
import { canAny, type Capability } from "@/lib/capabilities";
import type { Me } from "@/types/api";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Shown with this capability, or any one of a list, in the organisation being used. Operators have every one. */
  cap?: Capability | readonly Capability[];
  /** Operators only. */
  superOnly?: boolean;
  /** Members only (operators have their own version of the page). */
  membersOnly?: boolean;
  /** Exact match only (the dashboard is "/", which prefixes everything). */
  end?: boolean;
}

/** Settings opens for anyone who can use one of its organisation pages. */
export const SETTINGS_CAPS: readonly Capability[] = [
  "settings.view",
  "knowledge.view",
  "members.view",
  "usage.view",
  "setup.run",
  "dial_out.manage",
  "contacts.view",
  "appointments.manage",
  "branding.manage",
  "calls.block", // Blocked numbers (issue #35): receptionists unblock here
];

export function navItemVisible(item: NavItem, me: Me): boolean {
  if (item.superOnly && !me.is_super_admin) return false;
  if (item.membersOnly && me.is_super_admin) return false;
  if (item.cap === undefined) return true;
  return canAny(me, typeof item.cap === "string" ? [item.cap] : item.cap);
}

export const NAV_GROUPS: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Reception",
    items: [
      { to: "/", label: "Group dashboard", icon: LayoutDashboardIcon, superOnly: true, end: true },
      { to: "/", label: "Overview", icon: LayoutDashboardIcon, membersOnly: true, cap: "dashboard.view", end: true },
      { to: "/call-logs", label: "Call logs", icon: ListIcon, cap: "calls.view" },
      { to: "/appointments", label: "Appointments", icon: CalendarCheckIcon, cap: "appointments.view" },
      { to: "/reports", label: "Reports", icon: ChartColumnIcon, cap: "reports.view" },
    ],
  },
  {
    label: "Manage",
    items: [
      { to: "/settings", label: "Settings", icon: SlidersHorizontalIcon, cap: SETTINGS_CAPS },
      { to: "/audit", label: "Audit log", icon: ScrollTextIcon, cap: "audit.view" },
      { to: "/system", label: "System health", icon: ActivityIcon, superOnly: true },
    ],
  },
];
