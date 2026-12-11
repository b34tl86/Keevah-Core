// The Branding page's preview of the organisation's own sign-in page (#22): a miniature of
// features/login/AuthLayout.tsx, painted with the unsaved look like the dashboard preview. On a desktop it is the
// sign panel (the dark surface, with the dark-background logo or the Keevah mark) beside the form column; on a phone,
// one column (the page-surface logo, the welcome line, then the form).
import { PhoneCallIcon } from "lucide-react";
import type { ReactNode } from "react";
import { LogoMark } from "@/components/layout/BrandLogo";
import { APP_NAME } from "@/lib/app";
import { cn } from "@/lib/utils";
import type { lookFrom } from "@/theme/branding";
import { previewStyle, type PreviewMode, type PreviewScreen } from "./preview-tokens";

const RESTRICTED = "Access is restricted to authorised personnel. Activity is logged.";
const TAGLINE = "Every client's phone line, on one board.";
/** The real page never names the organisation, so neither does its preview. */
const LOGO_ALT = "Organisation logo";

export interface SigninPreviewProps {
  mode: PreviewMode;
  screen: PreviewScreen;
  theme: string;
  look: ReturnType<typeof lookFrom>;
  fontFamily: string;
  /** As on the dashboard, a weight the organisation didn't upload is never faked. */
  uploadedFont: boolean;
  logoLight: string | null;
  logoDark: string | null;
  /** The welcome line as typed (trimmed), saved or not. */
  welcome: string;
  /** Anything set: a look, a logo, a welcome line or a typeface. Unbranded shows Keevah's tagline. */
  branded: boolean;
}

/** One field as an outline, the way the form shows it. */
function FieldOutline({ label }: { label: string }) {
  return (
    <div className="space-y-1">
      <p className="text-[0.65rem] font-medium">{label}</p>
      <div className="h-6 rounded-md border bg-background" />
    </div>
  );
}

function FormColumn({ children }: { children?: ReactNode }) {
  return (
    <div className="space-y-3 p-4">
      {children}
      <div>
        <p className="font-heading text-lg leading-tight font-semibold">Sign in</p>
        <p className="text-[0.65rem] text-muted-foreground">{APP_NAME} administration</p>
      </div>
      <div className="space-y-2">
        <FieldOutline label="Work email" />
        <FieldOutline label="Password" />
      </div>
      <span className="block rounded-md bg-primary px-3 py-1.5 text-center text-xs font-medium text-primary-foreground">Sign in</span>
    </div>
  );
}

export function SigninPreview({
  mode,
  screen,
  theme,
  look,
  fontFamily,
  uploadedFont,
  logoLight,
  logoDark,
  welcome,
  branded,
}: SigninPreviewProps) {
  const hasLogo = !!(logoLight || logoDark);
  const welcomeLine = welcome ? (
    <p dir="auto" className="max-w-sm text-sm leading-tight font-semibold break-words">
      {welcome}
    </p>
  ) : null;
  const keevahMark = (
    <span className="flex size-6 items-center justify-center rounded-md bg-sidebar-primary text-sidebar-primary-foreground">
      <PhoneCallIcon className="size-3" aria-hidden="true" />
    </span>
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
      {screen === "desktop" ? (
        <div className="grid min-h-56 grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <div className="flex flex-col justify-between gap-4 bg-sidebar p-3 text-sidebar-foreground">
            {hasLogo ? (
              <LogoMark light={logoLight} dark={logoDark} alt={LOGO_ALT} surface="dark" className="max-h-6" />
            ) : (
              <div className="flex items-center gap-1.5">
                {keevahMark}
                <span className="grid leading-tight">
                  <span className="text-xs font-semibold">{APP_NAME}</span>
                  <span className="text-[0.6rem] text-sidebar-muted-foreground">AI Receptionist</span>
                </span>
              </div>
            )}
            {branded ? welcomeLine : <p className="text-sm leading-tight font-semibold text-balance">{TAGLINE}</p>}
            <p className="text-[0.6rem] text-sidebar-muted-foreground">{RESTRICTED}</p>
          </div>
          <FormColumn />
        </div>
      ) : (
        <FormColumn>
          {hasLogo ? (
            <LogoMark light={logoLight} dark={logoDark} alt={LOGO_ALT} surface="page" className="max-h-8" />
          ) : (
            <span className="flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <PhoneCallIcon className="size-4" aria-hidden="true" />
            </span>
          )}
          {welcomeLine}
        </FormColumn>
      )}
      {screen === "phone" && <p className="px-4 pb-3 text-[0.6rem] text-muted-foreground">{RESTRICTED}</p>}
    </div>
  );
}
