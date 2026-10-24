import {
  ActivityIcon,
  LayoutDashboardIcon,
  ListIcon,
  Rows3Icon,
  ScrollTextIcon,
  SlidersHorizontalIcon,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "@/types/api";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  roles: readonly Role[];
  /** Exact match only (the dashboard is "/", which prefixes everything). */
  end?: boolean;
}

export const NAV_GROUPS: Array<{ label: string; items: NavItem[] }> = [
  {
    label: "Reception",
    items: [
      { to: "/", label: "All organisations", icon: Rows3Icon, roles: ["super_admin"], end: true },
      { to: "/", label: "Overview", icon: LayoutDashboardIcon, roles: ["admin", "viewer"], end: true },
      { to: "/call-logs", label: "Call logs", icon: ListIcon, roles: ["super_admin", "admin", "viewer"] },
    ],
  },
  {
    label: "Manage",
    items: [
      { to: "/settings", label: "Settings", icon: SlidersHorizontalIcon, roles: ["super_admin", "admin"] },
      { to: "/audit", label: "Audit log", icon: ScrollTextIcon, roles: ["super_admin", "admin"] },
      { to: "/system", label: "System health", icon: ActivityIcon, roles: ["super_admin"] },
    ],
  },
];
