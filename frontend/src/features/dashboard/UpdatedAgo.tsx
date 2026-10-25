import { useNow } from "@/hooks/use-now";
import { ago } from "./figures";

/** "updated 12 s ago" / "updated 3 min ago", ticking each second; nothing before the first answer. */
export function UpdatedAgo({ at }: { at: number | undefined }) {
  const now = useNow();
  if (!at) return null;
  // The shared clock can lag the first answer by under a second; never say "-1 s".
  const seconds = Math.max(0, Math.floor((now - at) / 1000));
  return <span className="tabular-nums">updated {ago(seconds)}</span>;
}
