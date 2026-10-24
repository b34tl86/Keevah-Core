import * as React from "react"
import { cn } from "cn"

/**
 * A native <select> styled like <Input>. Native keeps long lists (400-odd time zones) searchable by
 * typing, works with react-hook-form's register(), and needs no portal or extra script.
 */
function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base outline-none",
        "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive md:text-sm dark:bg-input/30",
        className,
      )}
      {...props}
    />
  )
}

export { NativeSelect }
