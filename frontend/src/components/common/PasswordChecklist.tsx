import { CheckIcon, CircleIcon, XIcon } from "lucide-react";
import { cn } from "cn";
import { PASSWORD_RULES } from "@/features/users/password";

/** The password rules, ticked off as you type: used wherever a new password is chosen. */
export function PasswordChecklist({ id, value, invalid }: { id: string; value: string; invalid: boolean }) {
  return (
    <ul id={id} aria-label="Password requirements" className="grid gap-1 text-sm sm:grid-cols-2">
      {PASSWORD_RULES.map((rule) => {
        const met = rule.test(value);
        const failed = !met && invalid;
        const Icon = met ? CheckIcon : failed ? XIcon : CircleIcon;
        return (
          <li
            key={rule.key}
            data-met={met}
            className={cn(
              "flex items-center gap-2",
              met ? "text-foreground" : failed ? "text-destructive" : "text-muted-foreground",
            )}
          >
            <Icon aria-hidden="true" className={cn("size-4 shrink-0", met && "text-primary", !met && !failed && "size-3.5")} />
            <span>
              {rule.label}
              <span className="sr-only">{met ? " (met)" : " (not met)"}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
