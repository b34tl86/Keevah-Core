// Settings → Branding (#22): the organisation's theme, colours, typeface, logos and email footer, with a preview of
// how they look. Owners and admins (branding.manage); a super admin picks the organisation with ?tenant_id=, and
// allows branding for it first (Settings → Phone system → Organisation). Nothing is applied before Save, except a
// logo or a font file, which the server stores the moment it is uploaded.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Controller, useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { ME_KEY, useUser } from "@/auth/auth";
import { InfoTip } from "@/components/common/InfoTip";
import { PAGE_COLUMN } from "@/components/common/layout";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { Segmented } from "@/components/common/Segmented";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { tenantsQuery } from "@/features/tenants/api";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { accentDark, accentLight, forDarkText, forSidebar, forWhiteText, normalise } from "@/lib/brand-color";
import { cn } from "@/lib/utils";
import { errorMessage, isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { lookFrom } from "@/theme/branding";
import { themeOf } from "@/theme/themes";
import type { Branding } from "@/types/api";
import { adjustmentNote } from "./adjustment-note";
import { brandingApi, brandingKeys, brandingQuery, type BrandingSettings, type LogoVariant } from "./api";
import { emailColour, previewStyle, type PreviewMode, type PreviewScreen } from "./preview-tokens";
import { SigninLink } from "./SigninLink";
import { SigninPreview } from "./SigninPreview";
import { ThemePicker } from "./ThemePicker";
import { TypefaceSection } from "./TypefaceSection";
import { fontStack } from "./typefaces";

const PATH = "/settings/branding";
const FOOTER_MAX = 200;
const WELCOME_MAX = 120;
const WELCOME_ERROR = "The welcome line is one line of plain text, up to 120 characters.";
const NOT_ALLOWED = "A super admin needs to allow branding for this organisation.";
const OPTIONAL = "Leave blank to use the theme's own.";

const tryNormalise = (value: string): string | null => {
  try {
    return normalise(value);
  } catch {
    return null;
  }
};

const colour = z
  .string()
  .trim()
  .refine((v) => v === "" || tryNormalise(v) !== null, "Enter a colour like #1d4ed8.");

const schema = z.object({
  theme: z.string(),
  color: colour,
  accent: colour,
  sidebar: colour,
  font: z.string(),
  footer: z
    .string()
    .trim()
    .max(FOOTER_MAX, `Keep the footer to ${FOOTER_MAX} characters or fewer.`)
    // eslint-disable-next-line no-control-regex
    .refine((v) => !/[\u0000-\u001f\u007f]/.test(v), "Use plain text on one line."),
  welcome: z
    .string()
    .trim()
    // Characters (code points), as the server and the sign-in page (cleanLook) count them, not UTF-16 units.
    .refine((v) => [...v].length <= WELCOME_MAX, WELCOME_ERROR)
    // Control characters, line and paragraph separators, and bidi controls: as the server refuses them.
    // eslint-disable-next-line no-control-regex
    .refine((v) => !/[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(v), WELCOME_ERROR),
});
type Values = z.infer<typeof schema>;

const toValues = (b: BrandingSettings): Values => ({
  theme: b.theme,
  color: b.brand_color ?? "",
  accent: b.accent_color ?? "",
  sidebar: b.sidebar_color ?? "",
  font: b.font,
  footer: b.email_footer ?? "",
  welcome: b.signin_welcome ?? "",
});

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
        description="Your theme, colours, typeface, logo and email footer, on the dashboard and in call emails. Keevah keeps every colour readable."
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
  const { isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  // Only when a stored value changes (an upload replaces `saved` too); edits in progress stay.
  useEffect(
    () => form.reset(toValues(saved), { keepDirtyValues: true }),
    [form, saved.brand_color, saved.email_footer, saved.theme, saved.accent_color, saved.sidebar_color, saved.font, saved.signin_welcome], // eslint-disable-line react-hooks/exhaustive-deps
  );
  // The last font file went: the uploaded font can't be chosen any more.
  const hasFonts = saved.fonts.length > 0;
  useEffect(() => {
    if (!hasFonts && form.getValues("font") === "uploaded") form.setValue("font", saved.font, { shouldDirty: true });
  }, [hasFonts]); // eslint-disable-line react-hooks/exhaustive-deps

  const [theme, color, accent, sidebar, font, footer, welcome] = useWatch({
    control: form.control,
    name: ["theme", "color", "accent", "sidebar", "font", "footer", "welcome"],
  });
  // Which page the preview shows; "Preview sign-in page" switches it.
  const [view, setView] = useState<PreviewView>("dashboard");
  const brand = tryNormalise(color.trim());
  const ownAccent = tryNormalise(accent.trim());
  const ownSidebar = tryNormalise(sidebar.trim());
  const sidebarGiven = ownSidebar ?? brand; // a blank Sidebar follows Brand in light mode
  const own = themeOf(theme);

  // What the server stored is what the dashboard wears: re-read /auth/me, which applies it.
  const stored = (updated: BrandingSettings) => {
    queryClient.setQueryData(brandingKeys.detail(tenantId), updated);
    void queryClient.invalidateQueries({ queryKey: ME_KEY });
  };

  const save = useMutation({
    mutationFn: (v: Values) =>
      brandingApi.save(tenantId, {
        brand_color: tryNormalise(v.color.trim()),
        email_footer: v.footer.trim() || null,
        theme: v.theme,
        accent_color: tryNormalise(v.accent.trim()),
        sidebar_color: tryNormalise(v.sidebar.trim()),
        font: v.font,
        signin_welcome: v.welcome.trim() || null,
      }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      stored(updated);
      form.reset(toValues(updated));
      toast.success("Branding saved");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  // Back to the theme's colours: the three colours alone, whatever else is half edited. The theme and typeface
  // aren't sent, so they stay as saved.
  const reset = useMutation({
    mutationFn: () =>
      brandingApi.save(tenantId, { brand_color: null, email_footer: saved.email_footer, accent_color: null, sidebar_color: null }),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      stored(updated);
      for (const name of ["color", "accent", "sidebar"] as const) form.resetField(name, { defaultValue: "" });
      toast.success("Back to the theme's colours");
    },
    onError: (error) => setFormError(errorMessage(error)),
  });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate(v);
  });

  // The look as it would be saved, worked out here as the server would, for the preview. Its typeface is drawn
  // from the font stack instead, so a font not yet saved shows too.
  const draft: Branding = {
    theme,
    color_light: brand && forWhiteText(brand, theme),
    color_dark: brand && forDarkText(brand, theme),
    color_sidebar: sidebarGiven && forSidebar(sidebarGiven, theme),
    accent_light: ownAccent && accentLight(ownAccent, theme),
    accent_dark: ownAccent && accentDark(ownAccent, theme),
    font: "fira_sans",
    font_faces: [],
    logo_light_url: null,
    logo_dark_url: null,
  };
  const look = lookFrom(draft);
  const footerId = "brand-footer-input";
  const welcomeId = "brand-welcome-input";
  const welcomeText = welcome.trim();
  // Anything set: the look, a logo, a welcome line or a typeface (the unsaved ones count, as the preview shows them).
  const branded = look !== null || !!(saved.logo_light_url || saved.logo_dark_url) || !!welcomeText || font !== "fira_sans";

  return (
    <div className="space-y-6">
      <FormError message={formError} />
      <div className="grid items-start gap-6 @min-[52rem]:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="@container min-w-0 space-y-6">
          <form onSubmit={(e) => void onSubmit(e)} noValidate aria-label="Branding" className="space-y-6">
            <Section
              id="brand-theme"
              title="Theme"
              info="A theme sets the whole palette, in light and dark mode: the page, cards, borders, sidebar, text, and the success, warning and error colours. Each person still chooses light or dark mode for themselves."
            >
              <Controller
                control={form.control}
                name="theme"
                render={({ field }) => <ThemePicker value={field.value} saved={saved.theme} onChange={field.onChange} />}
              />
            </Section>

            <Section
              id="brand-colour"
              title="Colours"
              info="Brand is for buttons and links, Accent for highlights and selected items, and Sidebar for the side panel in light mode; in dark mode the sidebar keeps the theme's own. Keevah moves a colour only where text on it would be hard to read, to 7:1 on High Contrast, and says so under it."
            >
              <FieldGroup>
                <ColourField form={form} name="color" id="brand-color" label="Brand" pickerLabel="Pick a brand colour" fallback={own.light.primary!}>
                  <Note text={brand && adjustmentNote("brand", "light", brand, forWhiteText(brand, theme))} />
                  <Note text={brand && adjustmentNote("brand", "dark", brand, forDarkText(brand, theme))} />
                </ColourField>
                <ColourField form={form} name="accent" id="accent-color" label="Accent" pickerLabel="Pick an accent colour" fallback={own.light.accent!}>
                  <Note text={ownAccent && adjustmentNote("accent", "light", ownAccent, accentLight(ownAccent, theme))} />
                  <Note text={ownAccent && adjustmentNote("accent", "dark", ownAccent, accentDark(ownAccent, theme))} />
                </ColourField>
                <ColourField form={form} name="sidebar" id="sidebar-color" label="Sidebar" pickerLabel="Pick a sidebar colour" fallback={brand ?? own.light.sidebar!}>
                  {!ownSidebar && brand && <Note text="Follows Brand in light mode." />}
                  <Note text={sidebarGiven && adjustmentNote("sidebar", "light", sidebarGiven, forSidebar(sidebarGiven, theme))} />
                </ColourField>
                {(saved.brand_color || saved.accent_color || saved.sidebar_color) && (
                  <div>
                    <Button
                      type="button"
                      variant="outline"
                      className="min-h-11 sm:min-h-0"
                      disabled={reset.isPending}
                      onClick={() => {
                        setFormError(null);
                        reset.mutate();
                      }}
                    >
                      {reset.isPending && <Spinner data-icon="inline-start" />}
                      Use the theme&apos;s colours
                    </Button>
                  </div>
                )}
              </FieldGroup>
            </Section>

            <Section
              id="brand-typeface"
              title="Typeface"
              info="The typeface for the whole dashboard. The built-in fonts come with Keevah and load only for organisations that use them; Fira Sans stays behind every typeface, so text never disappears."
            >
              <Controller
                control={form.control}
                name="font"
                render={({ field }) => (
                  <TypefaceSection tenantId={tenantId} saved={saved} value={field.value} onChange={field.onChange} onStored={stored} />
                )}
              />
            </Section>

            <Section id="brand-footer" title="Email footer">
              <Field data-invalid={!!form.formState.errors.footer} className="[&>*:not([data-slot=field-description])]:max-w-xl">
                <div className="flex items-center gap-1">
                  <FieldLabel htmlFor={footerId}>Footer line</FieldLabel>
                  <InfoTip label="Footer line" id={`${footerId}-description`}>
                    One line of plain text at the bottom of call emails, such as your address or a phone number.
                  </InfoTip>
                </div>
                <Input
                  id={footerId}
                  aria-invalid={!!form.formState.errors.footer}
                  aria-describedby={`${footerId}-description${form.formState.errors.footer ? ` ${footerId}-error` : ""}`}
                  {...form.register("footer")}
                />
                <FieldError id={`${footerId}-error`}>{form.formState.errors.footer?.message}</FieldError>
              </Field>
            </Section>

            <Section
              id="brand-signin"
              title="Sign-in page"
              info="Your own sign-in page, with your logo, theme, typeface and welcome line. Signing in works as on Keevah's own page, and everyone lands in their own organisation."
            >
              <FieldGroup>
                <SigninLink path={saved.signin_path} url={saved.signin_url} />
                <Field data-invalid={!!form.formState.errors.welcome} className="[&>*:not([data-slot=field-description])]:max-w-xl">
                  <FieldLabel htmlFor={welcomeId}>Welcome line</FieldLabel>
                  <Input
                    id={welcomeId}
                    autoComplete="off"
                    aria-invalid={!!form.formState.errors.welcome}
                    aria-describedby={`${welcomeId}-description${form.formState.errors.welcome ? ` ${welcomeId}-error` : ""}`}
                    {...form.register("welcome")}
                  />
                  <FieldDescription id={`${welcomeId}-description`}>
                    Optional. One line of plain text, up to 120 characters, such as “Welcome to Acme&apos;s reception dashboard”.
                  </FieldDescription>
                  <FieldError id={`${welcomeId}-error`}>{form.formState.errors.welcome?.message}</FieldError>
                </Field>
                <div>
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-11 sm:min-h-0"
                    onClick={() => {
                      setView("signin");
                      document.getElementById("brand-preview")?.scrollIntoView({ block: "nearest" });
                    }}
                  >
                    Preview sign-in page
                  </Button>
                </div>
              </FieldGroup>
            </Section>

            {/* Floats at the bottom of the window while there's something to save, as the Settings save bar does. */}
            <div
              className={cn(
                "flex flex-wrap items-center gap-x-4 gap-y-2",
                isDirty &&
                  "sticky bottom-[var(--phone-bottom,0px)] z-10 rounded-xl border bg-card px-4 py-3 shadow-[0_-6px_16px_-8px_color-mix(in_oklab,var(--foreground)_22%,transparent)]",
              )}
            >
              <Button type="submit" className="min-h-11 sm:min-h-0" disabled={!isDirty || save.isPending}>
                {save.isPending && <Spinner data-icon="inline-start" />}
                Save
              </Button>
              {isDirty && <p className="text-sm text-muted-foreground">Nothing changes until you save.</p>}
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
        </div>

        <div className="min-w-0 @min-[52rem]:sticky @min-[52rem]:top-20">
          <PreviewSection
            theme={theme}
            look={look}
            fontFamily={fontStack(font)}
            uploadedFont={font === "uploaded"}
            emailColour={emailColour(brand, theme)}
            logoLight={saved.logo_light_url}
            logoDark={saved.logo_dark_url}
            footer={footer.trim()}
            welcome={welcomeText}
            branded={branded}
            view={view}
            onView={setView}
          />
        </div>
      </div>
    </div>
  );
}

/** One line under a colour field, or nothing. */
function Note({ text }: { text: string | null | false }) {
  return text ? <span className="block">{text}</span> : null;
}

/** A colour: a picker paired with a hex field, the hint, and what Keevah changed (`children`). */
function ColourField({
  form,
  name,
  id,
  label,
  pickerLabel,
  fallback,
  children,
}: {
  form: UseFormReturn<Values>;
  name: "color" | "accent" | "sidebar";
  id: string;
  label: string;
  pickerLabel: string;
  /** What a blank field gives (the theme's own colour; Brand for a Sidebar that follows it): the picker shows it. */
  fallback: string;
  children: ReactNode;
}) {
  const raw = useWatch({ control: form.control, name });
  const value = tryNormalise(raw.trim());
  const error = form.formState.errors[name]?.message;
  return (
    <Field data-invalid={!!error} className="[&>*:not([data-slot=field-description])]:max-w-sm">
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <div className="flex items-center gap-2">
        <input
          type="color"
          aria-label={pickerLabel}
          value={value ?? fallback}
          onChange={(e) => form.setValue(name, e.target.value, { shouldDirty: true, shouldValidate: true })}
          className="h-11 w-12 shrink-0 cursor-pointer rounded-md border bg-transparent p-1 sm:h-9"
        />
        <Input
          id={id}
          placeholder={fallback}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={!!error}
          aria-describedby={`${id}-note${error ? ` ${id}-error` : ""}`}
          className="min-h-11 font-mono sm:min-h-0"
          {...form.register(name)}
        />
      </div>
      <FieldDescription id={`${id}-note`}>
        <span className="block">{OPTIONAL}</span>
        {children}
      </FieldDescription>
      <FieldError id={`${id}-error`}>{error}</FieldError>
    </Field>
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

type Screen = PreviewScreen;
type PreviewView = "dashboard" | "signin";
const VIEWS: { value: PreviewView; label: string }[] = [
  { value: "dashboard", label: "Dashboard" },
  { value: "signin", label: "Sign-in page" },
];
const MODES: { value: PreviewMode; label: string }[] = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];
const SCREENS: { value: Screen; label: string }[] = [
  { value: "desktop", label: "Desktop" },
  { value: "phone", label: "Phone" },
];

function PreviewSection({
  view,
  onView,
  welcome,
  branded,
  ...props
}: Omit<PreviewProps, "mode" | "screen"> & {
  view: PreviewView;
  onView: (view: PreviewView) => void;
  welcome: string;
  branded: boolean;
}) {
  const [mode, setMode] = useState<PreviewMode>("light");
  const [screen, setScreen] = useState<Screen>("desktop");
  return (
    <Section id="brand-preview" title="Preview" description="How it will look once saved. Nothing changes until you press Save.">
      <div className="space-y-4">
        <div className="flex flex-wrap gap-x-4 gap-y-3 *:flex-1 sm:*:flex-none">
          <Segmented name="brand-preview-page" legend="Page" choices={VIEWS} value={view} onChange={onView} />
          <Segmented name="brand-preview-mode" legend="Mode" choices={MODES} value={mode} onChange={setMode} />
          <Segmented name="brand-preview-screen" legend="Screen" choices={SCREENS} value={screen} onChange={setScreen} />
        </div>
        {view === "signin" ? (
          <SigninPreview
            mode={mode}
            screen={screen}
            theme={props.theme}
            look={props.look}
            fontFamily={props.fontFamily}
            uploadedFont={props.uploadedFont}
            logoLight={props.logoLight}
            logoDark={props.logoDark}
            welcome={welcome}
            branded={branded}
          />
        ) : (
          <Preview {...props} mode={mode} screen={screen} />
        )}
      </div>
    </Section>
  );
}

interface PreviewProps {
  mode: PreviewMode;
  screen: Screen;
  theme: string;
  look: ReturnType<typeof lookFrom>;
  fontFamily: string;
  /** As on the dashboard, a weight the organisation didn't upload is never faked. */
  uploadedFont: boolean;
  emailColour: string;
  logoLight: string | null;
  logoDark: string | null;
  footer: string;
}

/**
 * The dashboard in one mode, on a desktop (top bar, sidebar, a card) or a phone (top bar, a card, the tab bar), and
 * the call email's header. The panel carries every variable the theme sets for the mode, then the unsaved look, so
 * it shows that mode whatever the viewer's, and Keevah's colours, not the brand live on the page, for a blank field.
 * The sidebar and the email header are dark surfaces: they show the dark-background logo, else the logo on a plate.
 */
function Preview({ mode, screen, theme, look, fontFamily, uploadedFont, emailColour, logoLight, logoDark, footer }: PreviewProps) {
  const img = "h-6 max-w-28 object-contain";
  const plate = "rounded bg-white p-0.5";
  const name = <span className="text-sm font-semibold">Your name</span>;
  const onTheme = mode === "light" ? logoLight : (logoDark ?? logoLight);
  const topMark = onTheme ? <img src={onTheme} alt="" className={cn(img, mode === "dark" && !logoDark && plate)} /> : name;
  const darkMark = logoDark ? (
    <img src={logoDark} alt="" className={img} data-testid="dark-surface-logo" />
  ) : logoLight ? (
    <img src={logoLight} alt="" className={cn(img, plate)} data-testid="dark-surface-logo" />
  ) : null;
  const content = (
    <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
      <div className="space-y-2 rounded-md border bg-card p-2.5 text-card-foreground">
        <div>
          <p className="text-sm font-semibold">Sarah Ahmed</p>
          <p className="text-xs text-muted-foreground">Wants a call back · 2:20 pm</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground">Button</span>
          <span className="rounded-md bg-accent px-2 py-1 text-xs text-accent-foreground">Highlight</span>
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5 text-xs font-medium">
        <span className="rounded-full bg-tone-success-bg px-2 py-0.5 text-tone-success-fg">Handled</span>
        <span className="rounded-full bg-tone-warning-bg px-2 py-0.5 text-tone-warning-fg">Waiting</span>
        <span className="rounded-full bg-tone-danger-bg px-2 py-0.5 text-tone-danger-fg">Hung up</span>
      </div>
    </div>
  );
  return (
    <div
      role="group"
      aria-label={`${mode === "light" ? "Light" : "Dark"} preview`}
      data-screen={screen}
      className={cn(
        mode === "dark" && "dark",
        "overflow-hidden border bg-background text-foreground",
        screen === "phone" ? "mx-auto w-full max-w-[20rem] rounded-2xl" : "rounded-lg",
      )}
      style={{ ...previewStyle(theme, mode, look), fontFamily, fontSynthesisWeight: uploadedFont ? "none" : undefined }}
    >
      <div className="flex items-center gap-2 border-b bg-card px-3 py-2 text-card-foreground">
        {topMark}
        <span className="ms-auto text-xs text-muted-foreground">Top bar</span>
      </div>
      {screen === "desktop" ? (
        <div className="flex min-h-40">
          <div className="flex w-28 shrink-0 flex-col gap-1 bg-sidebar p-2 text-sm text-sidebar-foreground">
            {darkMark && <div className="px-1 pb-1">{darkMark}</div>}
            <span className="rounded-md bg-sidebar-accent px-2 py-1 font-semibold text-sidebar-accent-foreground shadow-[inset_3px_0_0_var(--wayfinding)]">
              Sidebar
            </span>
            <span className="px-2 py-1 text-sidebar-muted-foreground">Calls</span>
          </div>
          {content}
        </div>
      ) : (
        <>
          <div className="min-h-40">{content}</div>
          <div className="grid grid-cols-3 bg-sidebar text-center text-xs text-sidebar-muted-foreground">
            <span className="bg-sidebar-accent py-2.5 font-semibold text-sidebar-accent-foreground shadow-[inset_0_3px_0_var(--wayfinding)]">
              Dashboard
            </span>
            <span className="py-2.5">Calls</span>
            <span className="py-2.5">Messages</span>
          </div>
        </>
      )}
      <div className="border-t">
        <div className="flex items-center gap-2 px-3 py-2" style={{ backgroundColor: emailColour, color: "#ffffff" }}>
          {darkMark ?? name}
          <span className="ms-auto text-xs">Email header</span>
        </div>
        {footer && <p className="px-3 py-2 text-xs text-muted-foreground">{footer}</p>}
      </div>
    </div>
  );
}
