import { EyeIcon, EyeOffIcon } from "lucide-react";
import { forwardRef, useState, type ComponentProps } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

type PasswordInputProps = Omit<ComponentProps<"input">, "type"> & {
  /** What the toggle reveals, for its name: "Show password", or "Show AMI password" with "AMI password". */
  toggleLabel?: string;
};

/**
 * A password field with its own show/hide toggle inside it. Each field has its own, so revealing one never
 * reveals another. Hidden again whenever it remounts.
 */
export const PasswordInput = forwardRef<HTMLInputElement, PasswordInputProps>(function PasswordInput(
  { toggleLabel = "password", className, ...props },
  ref,
) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Input
        ref={ref}
        type={show ? "text" : "password"}
        spellCheck={false}
        className={cn("pr-10", className)}
        {...props}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        className="absolute top-1/2 right-1 -translate-y-1/2"
        aria-label={`${show ? "Hide" : "Show"} ${toggleLabel}`}
        aria-pressed={show}
        onClick={() => setShow((s) => !s)}
      >
        {show ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
      </Button>
    </div>
  );
});

/**
 * "Current password", for every form that re-asks for it. Takes `form.register(...)` and the field's error,
 * and links the error to the input.
 */
export function CurrentPasswordField({
  id,
  error,
  ...input
}: Omit<ComponentProps<"input">, "type"> & { id: string; error?: string }) {
  return (
    <Field data-invalid={!!error}>
      <FieldLabel htmlFor={id}>Current password</FieldLabel>
      <PasswordInput
        id={id}
        autoComplete="current-password"
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : undefined}
        {...input}
      />
      <FieldError id={`${id}-error`}>{error}</FieldError>
    </Field>
  );
}
