import { useQuery } from "@tanstack/react-query";
import { SearchXIcon } from "lucide-react";
import { useParams } from "react-router";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState } from "@/components/common/states";
import { agoText } from "@/features/system/updates";
import { AuditLog } from "./AuditLogPage";
import { personQuery } from "./api";

/** One person's activity: the Audit log filtered to them, with when they last signed in and last did anything. */
export function PersonActivityPage() {
  const userId = Number(useParams().userId);
  const valid = Number.isInteger(userId) && userId > 0;
  const person = useQuery({ ...personQuery(userId), enabled: valid });
  const now = Date.now();
  const when = (value: string | null | undefined) => (value ? (agoText(value, now) ?? "Never") : "Never");

  if (!valid) {
    return (
      <div className="space-y-6">
        <PageHeader title="Activity" back={{ to: "/audit", label: "Audit log" }} />
        <EmptyState icon={SearchXIcon} title="We couldn't find that person." />
      </div>
    );
  }

  return (
    <AuditLog
      title={person.data?.name || person.data?.email || "Activity"}
      back={{ to: "/audit", label: "Audit log" }}
      person={userId}
      description={
        person.data ? (
          <>
            Last signed in {when(person.data.last_sign_in)}
            <br />
            Last active {when(person.data.last_active)}
          </>
        ) : person.isError ? (
          "Couldn't load this person."
        ) : (
          "Loading…"
        )
      }
    />
  );
}
