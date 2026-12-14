import { PageHeader } from "@/components/common/PageHeader";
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

export function AccountPage() {
  // The settings search links here with a section or field ("#two-step").
  useScrollToHash();
  return (
    <div className="space-y-6">
      <PageHeader title="My account" description="Your details, how you sign in, and where you're signed in." />
      <ProfileSection />
      <ExtensionSection />
      <AlertsSection />
      <TimeZoneSection />
      <PasswordSection />
      <TwoStepSection />
      <DevicesSection />
      <ReportEmailsSection />
      <ActivitySection />
    </div>
  );
}
