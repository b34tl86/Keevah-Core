import { Outlet } from "react-router";
import { useUser } from "@/auth/auth";
import { SETTINGS_CAPS } from "@/components/layout/nav";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { canAny } from "@/lib/capabilities";

/**
 * My account. The Settings menu links here ("You"), so for anyone who can open Settings it opens in Settings, with
 * the menu and the same column as every other settings page. Someone who can't gets the page on its own.
 */
export function AccountShell() {
  const user = useUser();
  return canAny(user, SETTINGS_CAPS) ? (
    <SettingsLayout />
  ) : (
    <div className="max-w-4xl">
      <Outlet />
    </div>
  );
}
