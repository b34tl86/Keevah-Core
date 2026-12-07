// Light / dark / follow-the-system theme. public/theme-init.js applies the same rule before
// React loads; this module keeps it in sync afterwards.
import { useSyncExternalStore } from "react";

export type ThemeChoice = "light" | "dark" | "system";
const KEY = "ng:theme";
const media = () => window.matchMedia("(prefers-color-scheme: dark)");

function readChoice(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

let choice: ThemeChoice =
  typeof window === "undefined" ? "system" : readChoice();
const listeners = new Set<() => void>();

export const resolveTheme = (c: ThemeChoice): "light" | "dark" =>
  c === "system" ? (media().matches ? "dark" : "light") : c;

function apply() {
  document.documentElement.classList.toggle(
    "dark",
    resolveTheme(choice) === "dark",
  );
  for (const listener of listeners) listener();
}

export function setTheme(next: ThemeChoice) {
  choice = next;
  try {
    if (next === "system") window.localStorage.removeItem(KEY);
    else window.localStorage.setItem(KEY, next);
  } catch {
    /* storage blocked: the choice still applies for this page view */
  }
  apply();
}

let watching = false;
function subscribe(listener: () => void) {
  listeners.add(listener);
  if (!watching) {
    watching = true;
    // While following the system, react to the OS switching light/dark.
    media().addEventListener("change", () => choice === "system" && apply());
  }
  return () => listeners.delete(listener);
}

export function useTheme() {
  const current = useSyncExternalStore(subscribe, () => choice);
  const resolved = useSyncExternalStore(subscribe, () => resolveTheme(choice));
  return { choice: current, resolved, setTheme };
}
