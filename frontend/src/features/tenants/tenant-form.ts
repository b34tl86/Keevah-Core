// Form rules for a new organisation. Mirrors backend/schemas/tenant.py TenantCreate and the
// patterns in backend/schemas/common.py.
import { z } from "zod";
import { charCount } from "@/features/users/form-errors";
import { passwordError } from "@/features/users/password";

export const DEFAULT_PERSONA =
  "You are the friendly, professional receptionist for this company. Greet callers warmly, keep answers brief, and help them reach the right team.";
export const PROMPT_MAX = 20_000;
const PORT_MESSAGE = "Enter a port between 1 and 65535.";

// Patterns copied from backend/schemas/common.py (Subdomain, Hostname, Extension).
const SUBDOMAIN = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const HOSTNAME = /^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$/;
const EXTENSION = /^[0-9]{1,15}$/;

export const tenantSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter the organisation's name.")
    .refine((v) => charCount(v) <= 200, "Use 200 characters or fewer."),
  subdomain: z
    .string()
    .trim()
    .min(1, "Enter a subdomain.")
    .max(63, "Use 63 characters or fewer.")
    .regex(SUBDOMAIN, "Use lowercase letters, digits and hyphens, and start and end with a letter or digit."),
  pbx_host: z
    .string()
    .trim()
    .min(1, "Enter the PBX host name or IP address.")
    .max(255, "Use 255 characters or fewer.")
    .regex(HOSTNAME, "Enter a host name or IP address, like pbx.example.com or 10.0.0.5."),
  pbx_port: z.number({ error: PORT_MESSAGE }).int(PORT_MESSAGE).min(1, PORT_MESSAGE).max(65535, PORT_MESSAGE),
  ami_username: z
    .string()
    .trim()
    .min(1, "Enter the AMI username.")
    .refine((v) => charCount(v) <= 100, "Use 100 characters or fewer."),
  ami_password: z
    .string()
    .min(1, "Enter the AMI password.")
    .refine((v) => charCount(v) <= 256, "Use 256 characters or fewer."),
  ai_fallback_extension: z
    .string()
    .trim()
    .min(1, "Enter a fallback extension.")
    .regex(EXTENSION, "Use digits only, up to 15."),
  ai_persona_prompt: z
    .string()
    .min(1, "Tell the receptionist how to behave.")
    .refine((v) => charCount(v) <= PROMPT_MAX, `Use ${PROMPT_MAX.toLocaleString("en-GB")} characters or fewer.`),
  // The first owner: optional. Leave both blank to add one later from Members.
  owner_email: z.string().trim().max(254, "Use 254 characters or fewer."),
  owner_name: z.string().trim().refine((v) => charCount(v) <= 200, "Use 200 characters or fewer."),
  owner_invite: z.boolean(),
  owner_password: z.string(),
}).superRefine((v, ctx) => {
  const named = v.owner_email !== "" || v.owner_name !== "";
  if (!named) return;
  if (!v.owner_email) ctx.addIssue({ code: "custom", path: ["owner_email"], message: "Enter their email address, or leave both blank." });
  else if (!z.string().email().safeParse(v.owner_email).success) ctx.addIssue({ code: "custom", path: ["owner_email"], message: "Enter a valid email address." });
  if (!v.owner_name) ctx.addIssue({ code: "custom", path: ["owner_name"], message: "Enter their full name, or leave both blank." });
  if (!v.owner_invite) {
    const problem = v.owner_password ? passwordError(v.owner_password) : "Set a password for them, or email an invite.";
    if (problem) ctx.addIssue({ code: "custom", path: ["owner_password"], message: problem });
  }
});
export type TenantFormInput = z.input<typeof tenantSchema>;
export type TenantFormValues = z.output<typeof tenantSchema>;

/** DOM order, for focusing the first field the server rejected. */
export const FIELD_ORDER = [
  "name",
  "subdomain",
  "pbx_host",
  "pbx_port",
  "ami_username",
  "ami_password",
  "ai_fallback_extension",
  "ai_persona_prompt",
  "owner_email",
  "owner_name",
  "owner_password",
] as const;

/** "Acme Trading Co." -> "acme-trading-co", trimmed to a valid 63-character subdomain. */
export function slugify(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+/, "")
    .slice(0, 63)
    .replace(/-+$/, "");
}
