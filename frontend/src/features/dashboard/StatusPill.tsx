import { cn } from "cn";
import { pluralize } from "@/lib/format";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import type { StatusPanel } from "./api";
import { checksToLookAt, failingTelephony, telephonyOff } from "./issues";

/**
 * The server status in plain words beside the page title, as a dot and a phrase: whether calls are being
 * answered, or how many checks need a look. It leads to the server status panel at the bottom of the page.
 */
export function StatusPill({ panel }: { panel: StatusPanel }) {
  const trouble = checksToLookAt(panel.items);
  const [tone, words]: [Tone, string] =
    failingTelephony(panel.items)
      ? ["danger", "Calls aren't being answered"]
      : trouble
        ? ["warning", pluralize(trouble, "thing to look at", "things to look at")]
        : telephonyOff(panel.items)
          ? ["neutral", "Live calls are off on this computer"]
          : ["success", "Calls are being answered"];
  return (
    <a
      href="#server-status"
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium whitespace-nowrap hover:underline",
        // 24px to look at, 44px to tap: the target reaches 10px above and below the pill.
        "relative before:absolute before:inset-x-0 before:-inset-y-2.5",
        TONE_CLASSES[tone],
      )}
    >
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-current" />
      {words}
    </a>
  );
}
