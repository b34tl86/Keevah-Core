import { PageHeader } from "@/components/common/PageHeader";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { AlertsSection } from "@/features/reception/AlertsSection";
import { AccountSummary } from "./AccountSummary";
import { ActivitySection } from "./ActivitySection";
import { DevicesSection } from "./DevicesSection";
import { ExtensionSection } from "./ExtensionSection";
import { PasswordSection } from "./PasswordSection";
import { ProfileSection } from "./ProfileSection";
import { ReportEmailsSection } from "./ReportEmailsSection";
import { TimeZoneSection } from "./TimeZoneSection";
import { TwoStepSection } from "./TwoStepSection";

export function AccountPage() {
  // The settings search links here with a section or field ("#two-step").
  useScrollToHash();
  return (
    <div className="space-y-6">
      <PageHeader title="My account" description="Your details, how you sign in, and where you're signed in." />

      <AccountSummary />

      {/* Two columns on a wide screen, one on a phone; each column is a stack of full-width cards. */}
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <ProfileSection />
          <ExtensionSection />
          <AlertsSection />
          <TimeZoneSection />
          <ReportEmailsSection />
        </div>
        <div className="space-y-6">
          <PasswordSection />
          <TwoStepSection />
          <DevicesSection />
          <ActivitySection />
        </div>
      </div>
    </div>
  );
}
