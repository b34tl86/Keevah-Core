// Mirrors backend/services/auth_service.py validate_password_strength() and the 256 max_length
// on schemas/user.py Password. Python's \d matches any Unicode decimal digit, hence \p{Nd}.
import { z } from "zod";
import { charCount } from "./form-errors";

export const PASSWORD_MIN_LENGTH = 12;
export const PASSWORD_MAX_LENGTH = 256;

export interface PasswordRule {
  key: string;
  /** Checklist text. */
  label: string;
  /** Phrase used in the error message: "Password needs …". */
  need: string;
  test: (value: string) => boolean;
}

export const PASSWORD_RULES: readonly PasswordRule[] = [
  {
    key: "length",
    label: `${PASSWORD_MIN_LENGTH}+ characters`,
    need: `at least ${PASSWORD_MIN_LENGTH} characters`,
    test: (v) => charCount(v) >= PASSWORD_MIN_LENGTH,
  },
  { key: "upper", label: "An uppercase letter", need: "an uppercase letter", test: (v) => /[A-Z]/.test(v) },
  { key: "lower", label: "A lowercase letter", need: "a lowercase letter", test: (v) => /[a-z]/.test(v) },
  { key: "digit", label: "A number", need: "a number", test: (v) => /\p{Nd}/u.test(v) },
  { key: "symbol", label: "A symbol", need: "a symbol", test: (v) => /[^A-Za-z0-9]/.test(v) },
];

function joinList(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** The validation message for a non-empty password, or null when it's acceptable. */
export function passwordError(value: string): string | null {
  if (charCount(value) > PASSWORD_MAX_LENGTH) return `Use ${PASSWORD_MAX_LENGTH} characters or fewer.`;
  const missing = PASSWORD_RULES.filter((rule) => !rule.test(value)).map((rule) => rule.need);
  return missing.length ? `Password needs ${joinList(missing)}.` : null;
}

/**
 * A new password that meets the rules, and a confirmation that matches it: the fields of NewPasswordFields.
 * Add a form's other fields with `z.object({ ... }).and(newPasswordSchema)`.
 */
export const newPasswordSchema = z
  .object({
    new_password: z.string().superRefine((value, ctx) => {
      const problem = value ? passwordError(value) : "Enter a new password.";
      if (problem) ctx.addIssue({ code: "custom", message: problem });
    }),
    confirm_password: z.string(),
  })
  .refine((v) => v.confirm_password === v.new_password, {
    path: ["confirm_password"],
    message: "The passwords don't match.",
  });
