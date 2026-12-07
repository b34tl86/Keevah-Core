// Settings → Branding (#22): the organisation's brand colour, logos and email footer, with a preview of how they
// look. Owners and admins (branding.manage); a super admin picks the organisation with ?tenant_id=, and allows
// branding for it first (Settings → Phone system → Organisation). Nothing is applied before Save, except a logo,
// which the server stores the moment it is uploaded.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { ME_KEY, useUser } from "@/auth/auth";
import { InfoTip } from "@/components/common/InfoTip";
import { PAGE_COLUMN } from "@/components/common/layout";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { tenantsQuery } from "@/features/tenants/api";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { forDarkText, forSidebar, forWhiteText, normalise } from "@/lib/brand-color";
import { cn } from "@/lib/utils";
import { errorMessage, isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { brandingApi, brandingKeys, brandingQuery, type BrandingSettings, type LogoVariant } from "./api";
import { DEFAULT_EMAIL_COLOR, KEEVAH_LIGHT } from "./preview-tokens";

const PATH = "/settings/branding";
const FOOTER_MAX = 200;
const NOT_ALLOWED = "A super admin needs to allow branding for this organisation.";
/** The picker needs a #rrggbb value even when the text field is blank or half typed. */
const PICKER_FALLBACK = "#262b33";

const tryNormalise = (value: string): string | null => {
  try {
    return normalise(value);
  } catch {
    return null;
  }
};

const schema = z.object({
  color: z
    .string()
    .trim()
    .refine((v) => v === "" || tryNormalise(v) !== null, "Enter a colour like #1d4ed8."),
  footer: z
    .string()
    .trim()
    .max(FOOTER_MAX, `Keep the footer to ${FOOTER_MAX} characters or fewer.`)
    // eslint-disable-next-line no-control-regex
    .refine((v) => !/[\u0000-\u001f\u007f]/.test(v), "Use plain text on one line."),
});
type Values = z.infer<typeof schema>;

const toValues = (b: BrandingSettings): Values => ({ color: b.brand_color ?? "", footer: b.email_footer ?? "" });

export function BrandingPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  // A super admin who hasn't chosen yet starts on the first organisation, as the other organisation pages do.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `${PATH}?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }
  return <Branding key={tenantId} tenantId={tenantId} />;
}

function Branding({ tenantId }: { tenantId: number }) {
  const branding = useQuery(brandingQuery(tenantId));
  return (
    <div className={`${PAGE_COLUMN} @container space-y-6`}>
      <PageHeader
        title="Branding"
        description="Your logo, colour and email footer on the dashboard and in call emails. Keevah keeps the colour readable."
      />
      {branding.isError ? (
        <ErrorState
          error={branding.error}
          title={isStatus(branding.error, 404) ? "Organisation not found" : "Couldn't load the branding settings"}
          onRetry={() => void branding.refetch()}
        />
      ) : !branding.data ? (
        <div aria-busy="true" className="space-y-6">
          <p role="status" className="sr-only">
            Loading branding settings…
          </p>
          <Skeleton className="h-64" aria-hidden="true" />
          <Skeleton className="h-48" aria-hidden="true" />
        </div>
      ) : !branding.data.allowed ? (
        <p role="note" className="rounded-lg border border-tone-warning-border bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg">
          {NOT_ALLOWED}
        </p>
      ) : (
        <BrandingForm tenantId={tenantId} saved={branding.data} />
      )}
    </div>
  );
}

function BrandingForm({ tenantId, saved }: { tenantId: number; saved: BrandingSettings }) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(saved) });
  const { errors, isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  // Only when the stored colour or footer changes (a logo upload replaces `saved` too); edits in progress stay.
  useEffect(() => form.reset(toValues(saved), { keepDirtyValues: true }), [form, saved.brand_color, saved.email_footer]); // eslint-disable-line react-hooks/exhaustive-deps

  const color = useWatch({ control: form.control, name: "color" });
  const footer = useWatch({ control: form.control, name: "footer" });
  const brand = tryNormalise(color.trim());

  // What the server stored is what the dashboard wears: re-read /auth/me, which applies it.
  const stored = (updated: BrandingSettings) => {
    queryClient.setQueryData(brandingKeys.detail(tenantId), updated);
    void queryClient.invalidateQueries({ queryKey: ME_KEY });
  };

  const save = useMutation({
    mutationFn: (v: Values) =>
      brandingApi.save(tenantId, { brand_color: tryNormalise(v.color.trim()), email_footer: v.footer.trim() || null }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      stored(updated);
      form.reset(toValues(updated));
      toast.success("Branding saved");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  // Back to Keevah's colours: the colour alone, whatever else is half edited.
  const reset = useMutation({
    mutationFn: () => brandingApi.save(tenantId, { brand_color: null, email_footer: saved.email_footer }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      stored(updated);
      form.resetField("color", { defaultValue: "" });
      toast.success("Back to Keevah's colours");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate(v);
  });

  const light = brand && forWhiteText(brand);
  const dark = brand && forDarkText(brand);
  const sidebar = brand && forSidebar(brand);
  const colourId = "brand-color";
  const footerId = "brand-footer-input";

  return (
    <div className="space-y-6">
      <FormError message={formError} />
      <form onSubmit={(e) => void onSubmit(e)} noValidate aria-label="Colour and footer" className="space-y-6">
        <Section
          id="brand-colour"
          title="Colour"
          info="One colour for buttons and the sidebar. Keevah darkens it a little where white text would be hard to read, and lightens it in dark mode."
        >
          <FieldGroup>
            <Field data-invalid={!!errors.color} className="[&>*:not([data-slot=field-description])]:max-w-sm">
              <FieldLabel htmlFor={colourId}>Brand colour</FieldLabel>
              <div className="flex items-center gap-2">
                <input
                  type="color"
                  aria-label="Pick a brand colour"
                  value={brand ?? PICKER_FALLBACK}
                  onChange={(e) => form.setValue("color", e.target.value, { shouldDirty: true, shouldValidate: true })}
                  className="h-9 w-12 shrink-0 cursor-pointer rounded-md border bg-transparent p-1"
                />
                <Input
                  id={colourId}
                  placeholder="#1d4ed8"
                  autoComplete="off"
                  spellCheck={false}
                  aria-invalid={!!errors.color}
                  aria-describedby={`${colourId}-note${errors.color ? ` ${colourId}-error` : ""}`}
                  className="font-mono"
                  {...form.register("color")}
                />
              </div>
              <FieldDescription id={`${colourId}-note`}>
                {brand === null ? "Blank uses Keevah's colours." : null}
                {light && light !== brand && <span className="block">Adjusted to {light} so text stays readable</span>}
                {sidebar && sidebar !== light && <span className="block">Sidebar: adjusted to {sidebar} so its text stays readable</span>}
                {dark && dark !== brand && <span className="block">In dark mode: adjusted to {dark} so text stays readable</span>}
              </FieldDescription>
              <FieldError id={`${colourId}-error`}>{errors.color?.message}</FieldError>
            </Field>
            {saved.brand_color !== null && (
              <div>
                <Button
                  type="button"
                  variant="outline"
                  disabled={reset.isPending}
                  onClick={() => {
                    setFormError(null);
                    reset.mutate();
                  }}
                >
                  {reset.isPending && <Spinner data-icon="inline-start" />}
                  Reset to Keevah's colours
                </Button>
              </div>
            )}
          </FieldGroup>
        </Section>

        <Section id="brand-footer" title="Email footer">
          <Field data-invalid={!!errors.footer} className="[&>*:not([data-slot=field-description])]:max-w-xl">
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor={footerId}>Footer line</FieldLabel>
              <InfoTip label="Footer line" id={`${footerId}-description`}>
                One line of plain text at the bottom of call emails, such as your address or a phone number.
              </InfoTip>
            </div>
            <Input
              id={footerId}
              aria-invalid={!!errors.footer}
              aria-describedby={`${footerId}-description${errors.footer ? ` ${footerId}-error` : ""}`}
              {...form.register("footer")}
            />
            <FieldError id={`${footerId}-error`}>{errors.footer?.message}</FieldError>
          </Field>
        </Section>

        <div className="flex items-center gap-3">
          <Button type="submit" disabled={!isDirty || save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" />}
            Save
          </Button>
        </div>
      </form>

      <Section
        id="brand-logos"
        title="Logos"
        info="A PNG, JPEG or WebP up to 256 KB and 2000 px on a side. The dark logo is for dark backgrounds; without one, the light logo is used."
        description="A logo is saved as soon as you upload it."
      >
        <div className="grid gap-4 @min-[40rem]:grid-cols-2">
          <LogoSlot tenantId={tenantId} variant="light" label="Logo" url={saved.logo_light_url} onStored={stored} onError={setFormError} />
          <LogoSlot
            tenantId={tenantId}
            variant="dark"
            label="Logo for dark backgrounds"
            url={saved.logo_dark_url}
            onStored={stored}
            onError={setFormError}
          />
        </div>
      </Section>

      <Section id="brand-preview" title="Preview" description="How it will look once saved. Nothing changes until you press Save.">
        <div className="grid gap-4 @min-[40rem]:grid-cols-2">
          <Preview theme="light" brand={brand} logoLight={saved.logo_light_url} logoDark={saved.logo_dark_url} footer={footer.trim()} />
          <Preview theme="dark" brand={brand} logoLight={saved.logo_light_url} logoDark={saved.logo_dark_url} footer={footer.trim()} />
        </div>
      </Section>
    </div>
  );
}

function LogoSlot({
  tenantId,
  variant,
  label,
  url,
  onStored,
  onError,
}: {
  tenantId: number;
  variant: LogoVariant;
  label: string;
  url: string | null;
  onStored: (updated: BrandingSettings) => void;
  onError: (message: string | null) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const inputId = `logo-${variant}`;
  const upload = useMutation({
    mutationFn: (file: File) => brandingApi.uploadLogo(tenantId, variant, file),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      onStored(updated);
      toast.success(`${label} saved`);
    },
    onError: (error) => onError(errorMessage(error)),
    onSettled: () => {
      if (input.current) input.current.value = "";
    },
  });
  const remove = useMutation({
    mutationFn: () => brandingApi.removeLogo(tenantId, variant),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      onStored(updated);
      toast.success(`${label} removed`);
    },
    onError: (error) => onError(errorMessage(error)),
  });
  const busy = upload.isPending || remove.isPending;

  return (
    <Field>
      <FieldLabel htmlFor={inputId}>{label}</FieldLabel>
      <div className={`${variant === "dark" ? "dark " : ""}flex h-24 items-center justify-center rounded-lg border bg-background`}>
        {url ? (
          <img src={url} alt={`Current ${label.toLowerCase()}`} className="max-h-16 max-w-[80%] object-contain" />
        ) : (
          <span className="text-sm text-muted-foreground">None</span>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={input}
          id={inputId}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          disabled={busy}
          className="max-w-full text-sm file:mr-3 file:rounded-md file:border file:bg-transparent file:px-3 file:py-1.5 file:text-sm"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            onError(null);
            upload.mutate(file);
          }}
        />
        {url && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => {
              onError(null);
              remove.mutate();
            }}
          >
            Remove
          </Button>
        )}
      </div>
    </Field>
  );
}

/**
 * One theme's preview: the top bar, the sidebar, a button and the email header, with the colour as the dashboard
 * would apply it (a theme with no brand colour keeps Keevah's own).
 */
/**
 * `brand`: the colour as typed (null for Keevah's). The light panel always carries the light tokens itself, so it
 * shows the light theme for a viewer in dark mode, and Keevah's colours, not the live brand, when the field is blank.
 * The sidebar and the email header are dark surfaces: they show the dark-background logo, else the logo on a plate.
 */
function Preview({ theme, brand, logoLight, logoDark, footer }: { theme: "light" | "dark"; brand: string | null; logoLight: string | null; logoDark: string | null; footer: string }) {
  const style =
    theme === "light"
      ? ({
          ...KEEVAH_LIGHT,
          colorScheme: "light",
          ...(brand ? { "--primary": forWhiteText(brand) } : {}),
          ...(brand ? { "--sidebar": forSidebar(brand), "--sidebar-foreground": "#ffffff" } : {}),
        } as CSSProperties)
      : brand
        ? ({ "--primary": forDarkText(brand), "--primary-foreground": "#14181d" } as CSSProperties)
        : undefined;
  const emailColour = brand ? forWhiteText(brand) : DEFAULT_EMAIL_COLOR;
  const img = "h-6 max-w-28 object-contain";
  const plate = "rounded bg-white p-0.5";
  const name = <span className="text-sm font-semibold">Your name</span>;
  const onTheme = theme === "light" ? logoLight : (logoDark ?? logoLight);
  const topMark = onTheme ? (
    <img src={onTheme} alt="" className={cn(img, theme === "dark" && !logoDark && plate)} />
  ) : (
    name
  );
  const darkMark = logoDark ? (
    <img src={logoDark} alt="" className={img} data-testid="dark-surface-logo" />
  ) : logoLight ? (
    <img src={logoLight} alt="" className={cn(img, plate)} data-testid="dark-surface-logo" />
  ) : null;
  return (
    <div
      role="group"
      aria-label={`${theme === "light" ? "Light" : "Dark"} preview`}
      className={`${theme === "dark" ? "dark " : ""}overflow-hidden rounded-lg border bg-background text-foreground`}
      style={style}
    >
      <div className="flex items-center gap-2 border-b bg-card px-3 py-2 text-card-foreground">
        {topMark}
        <span className="ml-auto text-xs text-muted-foreground">Top bar</span>
      </div>
      <div className="flex min-h-32">
        <div className="flex w-28 shrink-0 flex-col items-start gap-2 bg-sidebar p-3 text-sm text-sidebar-foreground">
          {darkMark}
          <span>Sidebar</span>
        </div>
        <div className="flex flex-1 items-start p-3">
          <span className="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground">Button</span>
        </div>
      </div>
      <div className="border-t">
        <div className="flex items-center gap-2 px-3 py-2" style={{ backgroundColor: emailColour, color: "#ffffff" }}>
          {darkMark ?? name}
          <span className="ml-auto text-xs">Email header</span>
        </div>
        {footer && <p className="px-3 py-2 text-xs text-muted-foreground">{footer}</p>}
      </div>
    </div>
  );
}
