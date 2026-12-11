// Settings → Branding (#22): the organisation's theme, colours, typeface, font files, logos and email footer
// (branding.manage).
import { queryOptions } from "@tanstack/react-query";
import { api, request } from "@/lib/api";

export type LogoVariant = "light" | "dark";

/** GET and PUT /api/tenants/{id}/branding. The light and dark colours are the brand colour as each theme uses it. */
export interface BrandingSettings {
  allowed: boolean;
  brand_color: string | null;
  color_light: string | null;
  color_dark: string | null;
  color_sidebar: string | null;
  email_footer: string | null;
  logo_light_url: string | null;
  logo_dark_url: string | null;
  theme: string;
  accent_color: string | null;
  sidebar_color: string | null;
  /** The accent as each mode uses it (readable under the theme's accent text). */
  accent_light: string | null;
  accent_dark: string | null;
  font: string;
  fonts: FontFile[];
  fonts_total_bytes: number;
  /** The welcome line on the organisation's own sign-in page. */
  signin_welcome: string | null;
  /** "/o/<short name>", or null when the short name can't be used in a link. */
  signin_path: string | null;
  /** The full address (from PUBLIC_BASE_URL), or null when that isn't set. */
  signin_url: string | null;
}

/** An uploaded font file: slot "400", "500", "600", "700" or "variable"; weight "400", or "300 700" for the variable font. */
export interface FontFile {
  slot: string;
  bytes: number;
  weight: string;
  url: string;
}

/** brand_color and email_footer are always sent: blank or null clears one. The rest change only when sent, so an
 *  older tab's save leaves them alone. */
export interface BrandingInput {
  brand_color: string | null;
  email_footer: string | null;
  theme?: string;
  accent_color?: string | null;
  sidebar_color?: string | null;
  font?: string;
  /** Changed only when sent; blank or null clears it. */
  signin_welcome?: string | null;
}

export const brandingKeys = {
  detail: (tenantId: number) => ["branding", tenantId] as const,
};

export const brandingQuery = (tenantId: number) =>
  queryOptions({
    queryKey: brandingKeys.detail(tenantId),
    queryFn: ({ signal }) => api.get<BrandingSettings>(`/api/tenants/${tenantId}/branding`, undefined, signal),
    staleTime: 0, // the form always starts from the server's current values
  });

/** Where an uploaded font file goes: one weight, or the variable font (which replaces the weights). */
export type FontSlot = "400" | "500" | "600" | "700" | "variable";

const base = (tenantId: number) => `/api/tenants/${tenantId}/branding`;
/** The server checks a font in a child process, up to 20 s, after up to 5 s waiting its turn. */
const FONT_UPLOAD_TIMEOUT_MS = 60_000;

export const brandingApi = {
  save: (tenantId: number, body: BrandingInput) => api.put<BrandingSettings>(base(tenantId), body),
  uploadLogo: (tenantId: number, variant: LogoVariant, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<BrandingSettings>(`${base(tenantId)}/logo/${variant}`, { method: "PUT", body: form });
  },
  removeLogo: (tenantId: number, variant: LogoVariant) => api.delete<BrandingSettings>(`${base(tenantId)}/logo/${variant}`),
  /** Stored at once, like a logo; the typeface changes only when the form is saved. Only sent once the person has
   *  ticked that they have the right to use the font. */
  uploadFont: (tenantId: number, slot: FontSlot, file: File) => {
    const form = new FormData();
    form.append("file", file);
    form.append("licence_confirmed", "true");
    return request<BrandingSettings>(`${base(tenantId)}/font/${slot}`, { method: "PUT", body: form, timeoutMs: FONT_UPLOAD_TIMEOUT_MS });
  },
  removeFont: (tenantId: number, slot: FontSlot) => api.delete<BrandingSettings>(`${base(tenantId)}/font/${slot}`),
};
