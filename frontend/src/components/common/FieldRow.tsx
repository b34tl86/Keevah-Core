import type { ReactNode } from "react";
import { cn } from "cn";

/** Two short fields side by side when there's room (in a FieldGroup, by its width; elsewhere from 640px). */
export function FieldRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      data-slot="field-row"
      className={cn("grid items-start gap-4 sm:grid-cols-2 @md/field-group:grid-cols-2", className)}
    >
      {children}
    </div>
  );
}
