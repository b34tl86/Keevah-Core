// Settings → Branding (#22): the organisation's brand colour, logos and email footer (branding.manage).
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

const base = (tenantId: number) => `/api/tenants/${tenantId}/branding`;

export const brandingApi = {
  save: (tenantId: number, body: BrandingInput) => api.put<BrandingSettings>(base(tenantId), body),
  uploadLogo: (tenantId: number, variant: LogoVariant, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<BrandingSettings>(`${base(tenantId)}/logo/${variant}`, { method: "PUT", body: form });
  },
  removeLogo: (tenantId: number, variant: LogoVariant) => api.delete<BrandingSettings>(`${base(tenantId)}/logo/${variant}`),
};
