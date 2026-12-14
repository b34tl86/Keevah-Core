// Which page "/" opens: the reception view or the dashboard. A receptionist starts on reception; anyone else on the
// dashboard; switching remembers the choice in this browser.
const KEY = "keevah.homeView";
export type HomeView = "reception" | "dashboard";

export function getHomeView(): HomeView | null {
  try {
    const v = localStorage.getItem(KEY);
    return v === "reception" || v === "dashboard" ? v : null;
  } catch {
    return null;
  }
}

export function setHomeView(view: HomeView): void {
  try {
    localStorage.setItem(KEY, view);
  } catch {
    // storage blocked: "/" keeps its default
  }
}
