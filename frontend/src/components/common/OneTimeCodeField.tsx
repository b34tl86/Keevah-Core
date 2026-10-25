import { forwardRef, type ComponentProps } from "react";
import { cn } from "cn";
import { Input } from "@/components/ui/input";

/**
 * A 6-digit code from an authenticator app or an email. Numeric keypad on phones, and the browser's
 * one-time-code autofill. `recovery` relaxes it for a recovery code (letters, a dash).
 */
export const OneTimeCodeField = forwardRef<HTMLInputElement, ComponentProps<"input"> & { recovery?: boolean }>(
  function OneTimeCodeField({ recovery = false, className, ...props }, ref) {
    return (
      <Input
        ref={ref}
        type="text"
        autoComplete={recovery ? "off" : "one-time-code"}
        inputMode={recovery ? "text" : "numeric"}
        autoCapitalize={recovery ? "characters" : "off"}
        spellCheck={false}
        maxLength={recovery ? 16 : 7}
        placeholder={recovery ? "XXXXX-XXXXX" : "123456"}
        className={cn("h-10 max-w-48 font-mono text-lg tracking-[0.2em] md:text-lg", className)}
        {...props}
      />
    );
  },
);
