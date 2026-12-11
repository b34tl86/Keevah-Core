import { PhoneCallIcon } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { LogoMark } from "@/components/layout/BrandLogo";
import { ThemeMenu } from "@/components/layout/HeaderMenus";
import { APP_NAME } from "@/lib/app";
import { useSignin, type SigninLook } from "./signin-look";

const RESTRICTED = "Access is restricted to authorised personnel. Activity is logged.";
/** The page never names the organisation: only its logo, theme, typeface and welcome line show. */
const LOGO_ALT = "Organisation logo";

/** On an organisation's own sign-in page with a look: the look, and whether it has a logo. */
function useBrandedLook(): { look: SigninLook | null; hasLogo: boolean } {
  const { look } = useSignin();
  if (!look?.branded) return { look: null, hasLogo: false };
  return { look, hasLogo: !!(look.logo_light_url || look.logo_dark_url) };
}

/**
 * The signed-out shell shared by sign-in and password reset: the charcoal sign panel on the left (from
 * 1024px) and the form column on the right. On an organisation's own sign-in page its logo takes the Keevah mark's
 * place, and its welcome line (or nothing) the tagline's.
 */
export function AuthLayout({ children }: { children: ReactNode }) {
  const { look, hasLogo } = useBrandedLook();
  return (
    <div className="grid min-h-svh lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      {/* The sign panel: the same charcoal and signage yellow as the app's sidebar. */}
      <aside className="hidden flex-col justify-between bg-sidebar p-10 text-sidebar-foreground lg:flex">
        {look && hasLogo ? (
          <div className="flex items-center">
            <LogoMark
              light={look.logo_light_url}
              dark={look.logo_dark_url}
              alt={LOGO_ALT}
              surface="dark"
              className="max-h-10"
            />
          </div>
        ) : (
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-md bg-sidebar-primary text-sidebar-primary-foreground">
              <PhoneCallIcon className="size-5" aria-hidden="true" />
            </span>
            <span className="grid leading-tight">
              <span className="text-lg font-semibold">{APP_NAME}</span>
              <span className="text-sm text-sidebar-muted-foreground">AI Receptionist</span>
            </span>
          </div>
        )}
        {look ? (
          look.welcome && (
            <p
              dir="auto"
              className="max-w-sm text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance break-words"
            >
              {look.welcome}
            </p>
          )
        ) : (
          <p className="max-w-sm text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance">
            Every client&apos;s phone line, on one board.
          </p>
        )}
        <p className="text-xs text-sidebar-muted-foreground">{RESTRICTED}</p>
      </aside>
      <div className="relative flex flex-col items-center justify-center bg-background px-4 py-12">
        <div className="absolute top-3 right-3">
          <ThemeMenu />
        </div>
        <main className="w-full max-w-sm">
          {children}
          <p className="mt-6 text-xs text-muted-foreground lg:hidden">{RESTRICTED}</p>
        </main>
      </div>
    </div>
  );
}

/**
 * The page's <h1> above the form card. Focusable from script (tabIndex -1) so a step change can move focus
 * to the new heading for screen readers.
 */
export function AuthHeading({
  title,
  description,
  descriptionId,
  eyebrow,
  ref,
}: {
  title: string;
  description?: ReactNode;
  /** Lets a field point aria-describedby at the instructions. */
  descriptionId?: string;
  /** A short line above the title, such as "Step 1 of 3". */
  eyebrow?: string;
  ref?: Ref<HTMLHeadingElement>;
}) {
  const { look, hasLogo } = useBrandedLook();
  return (
    <div className="mb-8">
      {/* Phones only: the sign panel shows these from 1024px. */}
      {look && hasLogo ? (
        <div className="mb-4 flex items-center lg:hidden">
          <LogoMark
            light={look.logo_light_url}
            dark={look.logo_dark_url}
            alt={LOGO_ALT}
            surface="page"
            className="max-h-11"
          />
        </div>
      ) : (
        <span className="mb-4 flex size-11 items-center justify-center rounded-md bg-primary text-primary-foreground lg:hidden">
          <PhoneCallIcon className="size-5" aria-hidden="true" />
        </span>
      )}
      {look?.welcome && (
        <p dir="auto" className="mb-6 text-base font-medium break-words lg:hidden">
          {look.welcome}
        </p>
      )}
      {eyebrow && <p className="mb-1 text-sm font-medium text-muted-foreground">{eyebrow}</p>}
      <h1
        ref={ref}
        tabIndex={-1}
        className="font-heading text-[2rem] leading-tight font-semibold tracking-[-0.02em] text-balance outline-none"
      >
        {title}
      </h1>
      {description && (
        <p id={descriptionId} className="mt-1 max-w-[65ch] text-sm text-muted-foreground">
          {description}
        </p>
      )}
    </div>
  );
}
