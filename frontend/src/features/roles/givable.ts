// What the Roles page says and checks about permissions the signed-in person may give.
import { useUser } from "@/auth/auth";
import type { Capability } from "@/lib/capabilities";

export const NOT_YOURS = "You don't have this permission yourself, so you can't give it.";
export const BUILT_IN_READ_ONLY = "Built-in roles can't be changed. Duplicate it to make your own.";

/** The permissions the signed-in person may give: their own (every one, for an operator). The API checks it too. */
export function useGivable(): (cap: Capability) => boolean {
  const me = useUser();
  return (cap) => me.is_super_admin || (me.active?.capabilities.includes(cap) ?? false);
}
