import {
  ActivityIcon,
  Building2Icon,
  LayoutDashboardIcon,
  ListIcon,
  ScrollTextIcon,
  SlidersHorizontalIcon,
  UsersIcon,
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
      { to: "/", label: "Overview", icon: LayoutDashboardIcon, roles: ["super_admin", "admin", "viewer"], end: true },
      { to: "/call-logs", label: "Call logs", icon: ListIcon, roles: ["super_admin", "admin", "viewer"] },
    ],
  },
  {
    label: "Administration",
    items: [
      { to: "/users", label: "Users", icon: UsersIcon, roles: ["super_admin", "admin"] },
      // Super admins open a specific organisation's settings from Organisations.
      { to: "/settings", label: "Reception settings", icon: SlidersHorizontalIcon, roles: ["admin"] },
      { to: "/tenants", label: "Organisations", icon: Building2Icon, roles: ["super_admin"] },
      { to: "/audit", label: "Audit log", icon: ScrollTextIcon, roles: ["super_admin", "admin"] },
      { to: "/system", label: "System", icon: ActivityIcon, roles: ["super_admin"] },
    ],
  },
];
