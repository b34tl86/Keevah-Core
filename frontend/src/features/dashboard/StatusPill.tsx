import { cn } from "cn";
import { pluralize } from "@/lib/format";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import type { StatusPanel } from "./api";

/**
 * The server status in plain words beside the page title, as a dot and a phrase: whether calls are being
 * answered, or how many checks need a look. It leads to the server status panel at the bottom of the page.
 */
export function StatusPill({ panel }: { panel: StatusPanel }) {
  const telephony = panel.items.find((i) => i.name === "telephony");
  const trouble = panel.items.filter((i) => i.status === "warning" || i.status === "error").length;
  const [tone, words]: [Tone, string] =
    telephony?.status === "error"
      ? ["danger", "Calls aren't being answered"]
      : trouble
        ? ["warning", pluralize(trouble, "thing to look at", "things to look at")]
        : ["success", "Calls are being answered"];
  return (
    <a
      href="#server-status"
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium whitespace-nowrap hover:underline",
        TONE_CLASSES[tone],
      )}
    >
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-current" />
      {words}
    </a>
  );
}
