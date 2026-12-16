import { useUser } from "@/auth/auth";
import { RoleBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Card } from "@/components/ui/card";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { AlertsSection } from "@/features/reception/AlertsSection";
import { ActivitySection } from "./ActivitySection";
import { DevicesSection } from "./DevicesSection";
import { ExtensionSection } from "./ExtensionSection";
import { PasswordSection } from "./PasswordSection";
import { ProfileSection } from "./ProfileSection";
import { ReportEmailsSection } from "./ReportEmailsSection";
import { TimeZoneSection } from "./TimeZoneSection";
import { TwoStepSection } from "./TwoStepSection";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0]!.slice(0, 2).toUpperCase();
  return `${parts[0]![0]}${parts[parts.length - 1]![0]}`.toUpperCase();
}

export function AccountPage() {
  // The settings search links here with a section or field ("#two-step").
  useScrollToHash();
  const me = useUser();

  const jumpLinks = [
    { href: "#profile", label: "Profile" },
    ...(!me.is_super_admin && me.memberships.length > 0 ? [{ href: "#extension", label: "Extension" }] : []),
    ...(me.is_super_admin ? [{ href: "#time-zone", label: "Time zone" }] : []),
    { href: "#password", label: "Password" },
    { href: "#two-step", label: "Two-step" },
    { href: "#devices", label: "Devices" },
    { href: "#report-emails", label: "Reports" },
    { href: "#activity", label: "Activity" },
  ];

  return (
    <div className="space-y-6">
      <PageHeader title="My account" description="Your details, how you sign in, and where you're signed in." />

      <Card className="gap-4 py-4">
        <div className="flex flex-col gap-4 px-(--card-spacing) sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-center gap-3.5">
            <div
              aria-hidden="true"
              className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-secondary text-sm font-semibold tracking-tight text-foreground"
            >
              {initials(me.full_name)}
            </div>
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="truncate font-semibold text-foreground">{me.full_name}</span>
                <RoleBadge role={me.active?.role ?? me.role} label={me.active?.role_name ?? undefined} />
              </div>
              <p className="truncate text-sm text-muted-foreground">{me.tenant_name ?? "All organisations"}</p>
            </div>
          </div>

          <nav aria-label="On this page" className="flex flex-wrap items-center gap-1.5">
            {jumpLinks.map((item) => (
              <a
                key={item.href}
                href={item.href}
                className="inline-flex h-8 items-center rounded-md border bg-background px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                {item.label}
              </a>
            ))}
          </nav>
        </div>
      </Card>

      {/* Two columns on a wide screen, one on a phone; each column is a stack of full-width cards. */}
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <ProfileSection />
          <ExtensionSection />
          <AlertsSection />
          <PasswordSection />
        </div>
        <div className="space-y-6">
          <TimeZoneSection />
          <TwoStepSection />
          <DevicesSection />
          <ReportEmailsSection />
          <ActivitySection />
        </div>
      </div>
    </div>
  );
}
