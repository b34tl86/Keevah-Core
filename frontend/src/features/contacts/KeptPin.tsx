// A title, not the Tooltip component: that pulls shared Radix code into the initial bundle.
import { PinIcon } from "lucide-react";
import { KEPT_TOOLTIP } from "./labels";
export function KeptPin() {
  return (
    <span role="img" aria-label={KEPT_TOOLTIP} title={KEPT_TOOLTIP} className="inline-flex shrink-0 text-muted-foreground">
      <PinIcon className="size-3.5" aria-hidden="true" />
    </span>
  );
}
