import { PageHeader } from "@/components/common/PageHeader";
import { ActivitySection } from "./ActivitySection";
import { DevicesSection } from "./DevicesSection";
import { PasswordSection } from "./PasswordSection";
import { ProfileSection } from "./ProfileSection";
import { TwoStepSection } from "./TwoStepSection";

export function AccountPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title="My account" description="Your details, how you sign in, and where you're signed in." />
      <ProfileSection />
      <PasswordSection />
      <TwoStepSection />
      <DevicesSection />
      <ActivitySection />
    </div>
  );
}
