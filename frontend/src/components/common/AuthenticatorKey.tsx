import { lazy, Suspense } from "react";
import { cn } from "cn";
import { Skeleton } from "@/components/ui/skeleton";
import type { TwoStepSetup } from "@/features/account/api";

// Its own chunk, so the QR library loads only for someone setting up two-step sign-in.
const QrCode = lazy(() => import("./QrCode"));

/** "JBSWY3DPEHPK3PXP" -> "JBSW Y3DP EHPK 3PXP": easier to read and type into the app. */
const groupInFours = (secret: string) => secret.match(/.{1,4}/g)?.join(" ") ?? secret;

/**
 * The new authenticator secret, to scan as a QR code or type in as a key. Skeletons until `setup` arrives.
 * Shared by setting up two-step sign-in on My account and on the sign-in page.
 */
export function AuthenticatorKey({ setup, className }: { setup?: TwoStepSetup; className?: string }) {
  if (!setup) {
    return (
      <div className={cn("grid gap-3", className)} role="status" aria-label="Loading">
        <Skeleton className="size-46" />
        <Skeleton className="h-5 w-56" />
      </div>
    );
  }
  return (
    <div className={cn("grid gap-3", className)}>
      <Suspense fallback={<Skeleton className="size-46" />}>
        <QrCode value={setup.otpauth_uri} />
      </Suspense>
      <div className="w-full space-y-1 text-sm">
        <p className="text-muted-foreground">Can&apos;t scan it? Enter this key instead</p>
        <p className="font-mono break-all select-all">{groupInFours(setup.secret)}</p>
      </div>
    </div>
  );
}
