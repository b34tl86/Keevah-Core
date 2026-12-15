// What each person wants to hear and see when calls come in. Kept in this browser, per person: a chime belongs to the
// speakers beside the screen, and a browser notification needs this browser's permission anyway.
import { useSyncExternalStore } from "react";
import { minutesInZone } from "@/lib/format";
import type { Me } from "@/types/api";

export interface AlertPrefs {
  /** A soft chime for a new call, a different one for a call that needs attention. */
  chime: boolean;
  /** A browser notification while the tab is hidden or the window is minimised. */
  notify: boolean;
  /** The live call count in the tab title, and a dot on the tab icon. */
  title: boolean;
  /** No sound between these times (the organisation's clock). */
  quiet: boolean;
  quietFrom: string;
  quietTo: string;
}

/** A receptionist hears the chime from the start; everyone else opts in. Notifications always wait for a yes. */
export function defaultPrefs(me: Pick<Me, "active">): AlertPrefs {
  return {
    chime: me.active?.role === "receptionist",
    notify: false,
    title: true,
    quiet: false,
    quietFrom: "18:00",
    quietTo: "08:00",
  };
}

const key = (userId: number) => `keevah.alerts.${userId}`;
const listeners = new Set<() => void>();
const cache = new Map<string, { raw: string | null; value: AlertPrefs }>();

function read(me: Pick<Me, "id" | "active">): AlertPrefs {
  const defaults = defaultPrefs(me);
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(key(me.id));
  } catch {
    // storage blocked: the defaults, and changes last until the page closes
  }
  const id = key(me.id);
  const hit = cache.get(id);
  // The same object while nothing changed, as useSyncExternalStore needs.
  if (hit && hit.raw === raw && hit.value.chime !== undefined) return hit.value;
  let saved: Partial<AlertPrefs> = {};
  try {
    saved = raw ? (JSON.parse(raw) as Partial<AlertPrefs>) : {};
  } catch {
    saved = {};
  }
  const value = { ...defaults, ...saved };
  cache.set(id, { raw, value });
  return value;
}

export function savePrefs(me: Pick<Me, "id" | "active">, next: AlertPrefs): void {
  try {
    localStorage.setItem(key(me.id), JSON.stringify(next));
  } catch {
    // storage blocked: nothing to keep it in
  }
  cache.delete(key(me.id));
  listeners.forEach((l) => l());
}

export function useAlertPrefs(me: Pick<Me, "id" | "active">): [AlertPrefs, (patch: Partial<AlertPrefs>) => void] {
  const prefs = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      window.addEventListener("storage", listener);
      return () => {
        listeners.delete(listener);
        window.removeEventListener("storage", listener);
      };
    },
    () => read(me),
  );
  return [prefs, (patch) => savePrefs(me, { ...prefs, ...patch })];
}

const minutes = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
};

/** True between quietFrom and quietTo on `zone`'s clock; a range such as 18:00 to 08:00 runs over midnight. */
export function inQuietHours(prefs: AlertPrefs, zone: string, at: number): boolean {
  if (!prefs.quiet) return false;
  const from = minutes(prefs.quietFrom);
  const to = minutes(prefs.quietTo);
  if (from === to) return false;
  const now = minutesInZone(zone, at);
  return from < to ? now >= from && now < to : now >= from || now < to;
}
