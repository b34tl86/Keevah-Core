import { PageHeader } from "@/components/common/PageHeader";
import { EmailSettingsSection } from "@/features/system/EmailSettingsSection";

export function EmailServerPage() {
  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader
        title="Email server"
        description="The mail server Keevah sends every organisation's call summaries through. Each organisation chooses who receives them in its own settings."
      />
      <EmailSettingsSection />
    </div>
  );
}
