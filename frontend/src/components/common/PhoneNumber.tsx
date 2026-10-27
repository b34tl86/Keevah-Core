import { cn } from "cn";
import { dialable, formatPhone } from "@/lib/phone";

/**
 * A phone number as people read it ("+971 50 555 0101"), kept on one line so it never breaks inside itself.
 * Text that isn't one number ("ask for Sam, after 5") is shown as written and wraps as words do.
 */
export function PhoneNumber({ value, className }: { value: string; className?: string }) {
  return (
    <span className={cn(dialable(value) !== null && "whitespace-nowrap tabular-nums", className)}>{formatPhone(value)}</span>
  );
}
