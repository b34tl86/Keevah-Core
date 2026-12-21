import type { ComponentType, ReactNode, Ref } from "react";
import { cn } from "cn";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

export type Choice<T extends string> = {
  value: T;
  label: string;
  /** Shown with the label, and alone where the row is tight (`compact`). */
  icon?: ComponentType<{ className?: string; "aria-hidden"?: boolean | "true" }>;
  /** On hover and focus: what the choice does, in a sentence. */
  hint?: string;
  disabled?: boolean;
};

/**
 * A segmented choice made of native radios, so it is one tab stop and the arrow keys move the choice. The chosen
 * segment is filled, as the dashboard's quick dates are. Each segment is a 44px target on phones.
 *
 * With icons, `compact` is the classes that hide each word where the row is tight (e.g. "lg:sr-only"):
 * there each segment is its icon, and its word stays for a screen reader. The hint says the rest on hover and focus.
 */
export function ChoiceSegments<T extends string>({
  legend,
  legendClassName,
  labelledBy,
  name,
  choices,
  value,
  onChange,
  inputRef,
  disabled = false,
  invalid = false,
  describedBy: description,
  error,
  compact,
  className,
}: {
  legend: string;
  legendClassName?: string;
  /** Text that finishes the group's name after the legend, e.g. "for billing". */
  labelledBy?: string;
  name: string;
  choices: Array<Choice<T>>;
  value: T;
  onChange: (value: T) => void;
  /** Where focus goes for an error: the chosen radio, or the first. */
  inputRef: Ref<HTMLInputElement>;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
  /** Shown under the choices: a hint, an error. */
  error?: ReactNode;
  compact?: string;
  className?: string;
}) {
  const focusIndex = Math.max(
    0,
    choices.findIndex((choice) => choice.value === value),
  );
  return (
    <div className={cn("min-w-0", className)}>
      <fieldset
        role="radiogroup"
        disabled={disabled}
        aria-labelledby={labelledBy ? `${name}-legend ${labelledBy}` : undefined}
        aria-invalid={invalid || undefined}
        aria-describedby={description}
      >
        <legend id={`${name}-legend`} className={legendClassName}>
          {legend}
        </legend>
        <div
          className={cn(
            "flex w-full overflow-hidden rounded-lg border bg-card @min-[24rem]:w-fit",
            invalid && "border-destructive ring-3 ring-destructive/20",
            disabled && "opacity-50",
          )}
        >
          {choices.map((choice, i) => {
            const Icon = choice.icon;
            const off = disabled || choice.disabled;
            const segment = (
              <label
                key={choice.value}
                data-choice={choice.value}
                className={cn(
                  // 30px from 640px, so with its border the control lines up with the 32px fields beside it.
                  "flex min-h-11 flex-1 items-center justify-center gap-1.5 px-3 py-1.5 text-center text-sm whitespace-nowrap transition-colors sm:min-h-0 sm:py-[5px] @min-[24rem]:flex-none",
                  // Drawn inside, in the segment's own text colour, so it shows on a chosen segment as on the others.
                  "has-focus-visible:outline-2 has-focus-visible:-outline-offset-4 has-focus-visible:outline-current",
                  off ? "cursor-not-allowed" : "cursor-pointer",
                  choice.disabled && "opacity-50",
                  choice.value === value
                    ? "bg-primary font-semibold text-primary-foreground"
                    : cn("text-muted-foreground", !off && "hover:bg-muted hover:text-foreground"),
                )}
              >
                <input
                  ref={i === focusIndex ? inputRef : undefined}
                  type="radio"
                  className="sr-only"
                  name={name}
                  value={choice.value}
                  checked={choice.value === value}
                  disabled={choice.disabled}
                  aria-disabled={choice.disabled || undefined}
                  onChange={() => onChange(choice.value)}
                />
                {Icon && <Icon className="size-4 shrink-0" aria-hidden="true" />}
                <span className={cn(Icon && compact)}>{choice.label}</span>
              </label>
            );
            if (!choice.hint) return segment;
            return (
              <Tooltip key={choice.value}>
                <TooltipTrigger asChild>{segment}</TooltipTrigger>
                <TooltipContent>{choice.hint}</TooltipContent>
              </Tooltip>
            );
          })}
        </div>
      </fieldset>
      {error}
    </div>
  );
}
