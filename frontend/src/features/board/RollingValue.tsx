import { useState } from "react";
import { cn } from "cn";

/**
 * A value on the board. Rows and columns never move; when the value changes it rolls in place, so the eye
 * finds the change without the list reshuffling. The first render doesn't roll.
 */
export function RollingValue({ value, className }: { value: string; className?: string }) {
  const [shown, setShown] = useState(value);
  const [rolls, setRolls] = useState(0);
  if (shown !== value) {
    // Adjusting state while rendering is React's pattern for reacting to a changed prop.
    setShown(value);
    setRolls((n) => n + 1);
  }
  return (
    <span className={cn("inline-flex overflow-hidden align-bottom", className)}>
      <span key={rolls} className={rolls ? "board-roll" : undefined}>
        {value}
      </span>
    </span>
  );
}
