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
  const under = (to: string) => pathname === to || pathname.startsWith(`${to}/`);
  if (item.except?.some(under)) return false;
  return item.end ? pathname === item.to : under(item.to);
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
                    if (item.children) {
                      const pages = item.children.filter((child) => navItemVisible(child, user));
                      return (
                        <SidebarMenuItem key={item.label}>
                          <span className="flex h-8 items-center px-2 text-xs font-semibold tracking-[0.08em] text-sidebar-muted-foreground uppercase group-data-[collapsible=icon]:hidden">
                            {item.label}
                          </span>
                          {/* Indented under a rule while open; folded to icons it is an ordinary list. */}
                          <ul
                            aria-label={item.label}
                            className="mx-3.5 flex flex-col gap-1 border-l border-sidebar-border pl-2.5 group-data-[collapsible=icon]:mx-0 group-data-[collapsible=icon]:border-0 group-data-[collapsible=icon]:pl-0"
                          >
                            {pages.map((page) => {
                              const on = isActive(page, pathname);
                              return (
                                <SidebarMenuItem key={page.to}>
                                  <SidebarMenuButton asChild isActive={on} tooltip={page.label}>
                                    <NavLink to={page.to} aria-current={on ? "page" : undefined}>
                                      <page.icon aria-hidden="true" />
                                      <span>{page.label}</span>
                                    </NavLink>
                                  </SidebarMenuButton>
                                </SidebarMenuItem>
                              );
                            })}
                          </ul>
                        </SidebarMenuItem>
                      );
                    }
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
