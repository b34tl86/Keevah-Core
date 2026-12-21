import { useRef, type ComponentProps } from "react";
import { useWatch, type Control } from "react-hook-form";
import { cn } from "cn";
import { Textarea } from "@/components/ui/textarea";
import type { SettingsValues } from "./settings-form";
import { isSwitchedOff } from "./switched-off";

// The textarea's own box, text and wrapping, so the layer over it lines up letter for letter.
const SAME_BOX = "rounded-lg border px-2.5 py-2 text-base md:text-sm leading-relaxed [scrollbar-gutter:stable]";

/**
 * The instructions box. With a switched-off line (//), its text is drawn by a layer over the box, the switched-off
 * lines grey and crossed out; the box keeps the caret, the selection and everything typed. Without one it's the
 * plain box.
 */
export function InstructionsInput({
  control,
  className,
  onScroll,
  ...props
}: ComponentProps<"textarea"> & { control: Control<SettingsValues> }) {
  const value = useWatch({ control, name: "ai_persona_prompt" }) ?? "";
  const layer = useRef<HTMLDivElement>(null);
  const lines = value.split("\n");
  const marked = lines.some(isSwitchedOff);
  return (
    <div className="relative">
      <Textarea
        {...props}
        className={cn(className, marked && cn(SAME_BOX, "text-transparent caret-foreground"))}
        onScroll={(event) => {
          if (layer.current) layer.current.scrollTop = event.currentTarget.scrollTop;
          onScroll?.(event);
        }}
      />
      {marked && (
        <div
          ref={layer}
          aria-hidden="true"
          data-testid="instructions-lines"
          className={cn(SAME_BOX, "pointer-events-none absolute inset-0 overflow-hidden border-transparent whitespace-pre-wrap break-words")}
        >
          {lines.map((line, index) => (
            <span
              key={index}
              data-off={isSwitchedOff(line) || undefined}
              className={cn(isSwitchedOff(line) && "text-muted-foreground line-through")}
            >
              {line}
              {index < lines.length - 1 ? "\n" : ""}
            </span>
          ))}
          {/* a last empty line still takes its height, as it does in the box */}
          {"​"}
        </div>
      )}
    </div>
  );
}
