// A row of mutually exclusive choices, as one radiogroup: one tab stop, the arrow keys move the choice.
import { useId, type ReactNode } from "react";
import { cn } from "cn";

export function Segmented<T extends string>({
  name,
  legend,
  choices,
  value,
  onChange,
  className,
  description,
}: {
  name: string;
  legend: string;
  choices: Array<{ value: T; label: ReactNode; disabled?: boolean }>;
  value: T;
  onChange: (value: T) => void;
  className?: string;
  /** A line under the choices, read with the group: say here why a choice is off. */
  description?: ReactNode;
}) {
  const legendId = useId();
  const descriptionId = useId();
  return (
    <fieldset role="radiogroup" aria-labelledby={legendId}
      aria-describedby={description ? descriptionId : undefined}
      className={cn("min-w-0", className)}>
      <legend id={legendId} className="mb-1.5 block text-xs font-medium text-muted-foreground">
        {legend}
      </legend>
      <div className="flex w-full overflow-hidden rounded-lg border bg-card sm:w-fit">
        {choices.map((choice) => (
          <label
            key={choice.value}
            className={cn(
              "flex min-h-11 flex-1 items-center justify-center px-3 py-1.5 min-w-0 text-center text-sm whitespace-normal transition-colors sm:whitespace-nowrap sm:min-h-0 sm:flex-none sm:py-[5px]",
              "has-focus-visible:outline-2 has-focus-visible:-outline-offset-4 has-focus-visible:outline-current",
              choice.disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
              choice.value === value
                ? "bg-primary font-semibold text-primary-foreground"
                : cn("text-muted-foreground", !choice.disabled && "hover:bg-muted hover:text-foreground"),
            )}
          >
            <input
              type="radio"
              className="sr-only"
              name={name}
              value={choice.value}
              checked={choice.value === value}
              disabled={choice.disabled}
              aria-disabled={choice.disabled || undefined}
              onChange={() => onChange(choice.value)}
            />
            {choice.label}
          </label>
        ))}
      </div>
      {description && (
        <p id={descriptionId} className="mt-1.5 text-sm text-muted-foreground">
          {description}
        </p>
      )}
    </fieldset>
  );
}
