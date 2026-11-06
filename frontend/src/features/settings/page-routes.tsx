// The organisation settings pages as routes under /settings, loaded up front: for tests that render the Settings area
// as the app does. The app's router lists the same pages, lazily.
import type { RouteObject } from "react-router";
import { FORM_PAGES } from "./pages";
import { ReceptionRedirect, SettingsPage } from "./SettingsPage";

export const formPageRoutes = (): RouteObject[] => [
  { path: "reception", element: <ReceptionRedirect /> },
  ...Object.values(FORM_PAGES).map((page) => ({
    path: page.path.replace("/settings/", ""),
    element: <SettingsPage key={page.id} page={page} />,
  })),
];
