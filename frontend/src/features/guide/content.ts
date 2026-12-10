// The About Keevah page's steps and cards. The same list (backend/guide/features.json) feeds the help chat;
// tests/test_guide_features.py keeps the two copies equal.
import { canAny, type Capability } from "@/lib/capabilities";
import type { Me } from "@/types/api";
import data from "./features.json";

export type Step = { id: string; title: string; text: string; linkLabel: string; to: string; cap?: Capability | Capability[] };
export type Feature = Step & { icon: string; tone: string };

export const STEPS = data.steps as Step[];
export const FEATURES = data.features as Feature[];

/** What this person may open: an item with no capability is for everyone; a list passes on any one. */
export function visible<T extends { cap?: Capability | readonly Capability[] }>(items: readonly T[], me: Me | null | undefined): T[] {
  return items.filter((i) => i.cap === undefined || canAny(me, [i.cap].flat() as Capability[]));
}
