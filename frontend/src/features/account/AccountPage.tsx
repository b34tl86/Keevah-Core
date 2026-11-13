import { PageHeader } from "@/components/common/PageHeader";
import { PAGE_COLUMN } from "@/components/common/layout";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { ActivitySection } from "./ActivitySection";
import { DevicesSection } from "./DevicesSection";
import { ExtensionSection } from "./ExtensionSection";
import { PasswordSection } from "./PasswordSection";
import { ProfileSection } from "./ProfileSection";
import { TwoStepSection } from "./TwoStepSection";

export function AccountPage() {
  // The settings search links here with a section or field ("#two-step").
  useScrollToHash();
  return (
    <div className={`mx-auto ${PAGE_COLUMN} space-y-6`}>
      <PageHeader title="My account" description="Your details, how you sign in, and where you're signed in." />
      <ProfileSection />
      <ExtensionSection />
      <PasswordSection />
      <TwoStepSection />
      <DevicesSection />
      <ActivitySection />
    </div>
  );
}
