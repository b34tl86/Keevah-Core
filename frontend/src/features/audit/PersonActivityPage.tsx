import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { agoText } from "@/features/system/updates";
import { AuditLog } from "./AuditLogPage";
import { personQuery } from "./api";

/** One person's activity: the Audit log filtered to them, with when they last signed in and last did anything. */
export function PersonActivityPage() {
  const userId = Number(useParams().userId);
  const person = useQuery({ ...personQuery(userId), enabled: Number.isInteger(userId) && userId > 0 });
  const now = Date.now();
  const when = (value: string | null | undefined) => (value ? (agoText(value, now) ?? "Never") : "Never");

  return (
    <AuditLog
      title={person.data?.name ?? "Activity"}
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
