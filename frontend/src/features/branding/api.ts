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
}

/** Both fields are always sent: blank or null clears one. */
export interface BrandingInput {
  brand_color: string | null;
  email_footer: string | null;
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
