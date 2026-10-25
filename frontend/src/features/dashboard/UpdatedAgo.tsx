import { useNow } from "@/hooks/use-now";

/** "updated 12 s ago" / "updated 3 min ago", ticking each second; nothing before the first answer. */
export function UpdatedAgo({ at }: { at: number | undefined }) {
  const now = useNow();
  if (!at) return null;
  // The shared clock can lag the first answer by under a second; never say "-1 s".
  const seconds = Math.max(0, Math.floor((now - at) / 1000));
  return (
    <span className="tabular-nums">
      {seconds < 60 ? `updated ${seconds} s ago` : `updated ${Math.floor(seconds / 60)} min ago`}
    </span>
  );
}
