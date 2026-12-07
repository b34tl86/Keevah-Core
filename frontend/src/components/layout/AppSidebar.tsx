import { PhoneCallIcon } from "lucide-react";
import { NavLink, useLocation } from "react-router";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar";
import { useUser } from "@/auth/auth";
import { APP_NAME } from "@/lib/app";
import { zoneLabel } from "@/lib/format";
import { useBranding } from "@/auth/use-branding";
import { BrandLogo } from "./BrandLogo";
import { NAV_GROUPS, navItemVisible, type NavItem } from "./nav";

function isActive(item: NavItem, pathname: string) {
  return item.end ? pathname === item.to : pathname === item.to || pathname.startsWith(`${item.to}/`);
}

export function AppSidebar() {
  const user = useUser();
  const { pathname } = useLocation();
  const logos = useBranding().branding;
  const branded = Boolean(logos?.logo_light_url || logos?.logo_dark_url);

  return (
    <Sidebar collapsible="icon" aria-label="Main navigation">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild tooltip={APP_NAME}>
              <NavLink to="/">
                {branded ? (
                  <BrandLogo surface="dark" />
                ) : (
                  <>
                    <span className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                      <PhoneCallIcon className="size-4" aria-hidden="true" />
                    </span>
                    <span className="grid flex-1 text-left leading-tight">
                      <span className="truncate text-base font-semibold tracking-[-0.01em]">{APP_NAME}</span>
                      <span className="truncate text-xs text-sidebar-muted-foreground">AI Receptionist</span>
                    </span>
                  </>
                )}
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        {NAV_GROUPS.map((group) => {
          const items = group.items.filter((item) => navItemVisible(item, user));
          if (!items.length) return null;
          return (
            <SidebarGroup key={group.label}>
              <SidebarGroupLabel className="font-semibold tracking-[0.08em] text-sidebar-muted-foreground uppercase">
                {group.label}
              </SidebarGroupLabel>
              <SidebarGroupContent>
                <SidebarMenu>
                  {items.map((item) => {
                    const active = isActive(item, pathname);
                    return (
                      <SidebarMenuItem key={item.to}>
                        <SidebarMenuButton asChild isActive={active} tooltip={item.label}>
                          <NavLink to={item.to} end={item.end} aria-current={active ? "page" : undefined}>
                            <item.icon aria-hidden="true" />
                            <span>{item.label}</span>
                          </NavLink>
                        </SidebarMenuButton>
                      </SidebarMenuItem>
                    );
                  })}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          );
        })}
      </SidebarContent>

      <SidebarFooter className="group-data-[collapsible=icon]:hidden">
        <p className="px-2 pb-1 text-xs text-sidebar-muted-foreground">
          Times shown in {zoneLabel()} · <kbd className="font-mono">Ctrl/⌘ B</kbd> collapses the menu
        </p>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
