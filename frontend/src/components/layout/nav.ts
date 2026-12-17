import {
  ActivityIcon,
  BanIcon,
  BookOpenIcon,
  BookUserIcon,
  CalendarCheckIcon,
  ChartColumnIcon,
  LayoutDashboardIcon,
  ListIcon,
  ScrollTextIcon,
  UserRoundIcon,
  UsersRoundIcon,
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
  /** A heading over indented pages rather than a page itself. Shown while any one of them is. */
  children?: NavItem[];
  /** Paths under this item that belong to another item, so it isn't marked as the current page for them. */
  except?: readonly string[];
}

/** Settings opens for anyone who can use one of its organisation pages. */
export const SETTINGS_CAPS: readonly Capability[] = [
  "settings.view",
  "settings.staff", // the staff list, without the rest of settings
  "settings.sharing", // who on the staff list a call can be emailed to (the Staff page)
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

/** Who can open the Staff directory page (the same caps its route asks for). */
const STAFF_PAGE_CAPS: readonly Capability[] = ["settings.view", "settings.staff", "settings.sharing"];
const DIRECTORY_PATHS = ["/settings/contacts", "/settings/staff", "/settings/blocked-numbers"] as const;

/** What puts Settings in the sidebar. Contacts and Blocked numbers have their own place under Directory, so holding
 * only those two doesn't add a Settings entry (the /settings routes still open for them). */
export const NAV_SETTINGS_CAPS: readonly Capability[] = SETTINGS_CAPS.filter(
  (cap) => cap !== "contacts.view" && cap !== "calls.block",
);

export function navItemVisible(item: NavItem, me: Me): boolean {
  if (item.children) return item.children.some((child) => navItemVisible(child, me));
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
      { to: "/reception", label: "Reception", icon: UserRoundIcon, membersOnly: true, cap: "dashboard.view" },
      { to: "/call-logs", label: "Call logs", icon: ListIcon, cap: "calls.view" },
      { to: "/appointments", label: "Appointments", icon: CalendarCheckIcon, cap: "appointments.view" },
      { to: "/reports", label: "Reports", icon: ChartColumnIcon, cap: "reports.view" },
      {
        // The pages stay where they are in Settings; this is a way in from the sidebar.
        to: "/settings/contacts",
        label: "Directory",
        icon: BookUserIcon,
        children: [
          { to: "/settings/staff", label: "Staff directory", icon: UsersRoundIcon, cap: STAFF_PAGE_CAPS },
          { to: "/settings/contacts", label: "Contacts", icon: BookUserIcon, cap: "contacts.view" },
          { to: "/settings/blocked-numbers", label: "Blocked numbers", icon: BanIcon, cap: "calls.block" },
        ],
      },
    ],
  },
  {
    label: "Manage",
    items: [
      { to: "/settings", label: "Settings", icon: SlidersHorizontalIcon, cap: NAV_SETTINGS_CAPS, except: DIRECTORY_PATHS },
      { to: "/audit", label: "Audit log", icon: ScrollTextIcon, cap: "audit.view" },
      { to: "/system", label: "System health", icon: ActivityIcon, superOnly: true },
      { to: "/about", label: "About Keevah", icon: BookOpenIcon, cap: "guide.view" },
    ],
  },
];

export interface PhoneTab {
  to: string;
  label: "Dashboard" | "Calls" | "Messages" | "More";
  end?: boolean;
}

const dashboardItem = (me: Me) => NAV_GROUPS.flatMap((g) => g.items).find((i) => i.to === "/" && navItemVisible(i, me));

/** The phone's bottom tabs: a tab the person can't use is left out. More is always there. */
export function phoneTabs(me: Me): PhoneTab[] {
  const tabs: PhoneTab[] = [];
  if (dashboardItem(me)) tabs.push({ to: "/", label: "Dashboard", end: true });
  if (canAny(me, ["calls.view"])) {
    tabs.push({ to: "/call-logs", label: "Calls" }, { to: "/messages", label: "Messages" });
  }
  tabs.push({ to: "/more", label: "More", end: true });
  return tabs;
}

/** Everything the tabs leave out, in the sidebar's groups, then the person's own account. */
export function moreItems(me: Me): Array<{ label: string; items: NavItem[] }> {
  const groups = NAV_GROUPS.map((g) => ({
    label: g.label,
    items: g.items
      .filter((i) => i.to !== "/" && i.to !== "/call-logs" && navItemVisible(i, me))
      .flatMap((i) => (i.children ? i.children.filter((child) => navItemVisible(child, me)) : [i])),
  })).filter((g) => g.items.length > 0);
  return [...groups, { label: "Account", items: [{ to: "/account", label: "My account", icon: UserRoundIcon }] }];
}
