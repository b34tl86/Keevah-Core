// Who a call's caller ID belonged to on the staff list (issue #28), in the call log's and the live card's words.
import type { StaffMatch, StaffMatchRule } from "@/types/api";

const RULES: Record<StaffMatchRule, string> = {
  extension: "their extension",
  prefix: "their extension after a prefix",
  last_digits: "the number's last digits",
  name: "the caller ID name",
};

/** "Recognised as John Smith", "Not recognised", ...; null for calls from before it was recorded. */
export function staffMatchLabel(match: StaffMatch | null | undefined, names: string[] | null | undefined): string | null {
  const people = names ?? [];
  switch (match) {
    case "recognised":
      return people[0] ? `Recognised as ${people[0]}` : "Recognised";
    case "ambiguous":
      return people.length ? `Shared extension: ${people.join(" or ")}` : "Shared extension";
    case "not_recognised":
      return "Not recognised";
    case "unavailable":
      return "Not recognised: the staff list wasn't loaded";
    default:
      return null;
  }
}

/** As staffMatchLabel, with how it matched: "Recognised as John Smith (by their extension after a prefix)". */
export function staffMatchDetail(
  match: StaffMatch | null | undefined,
  names: string[] | null | undefined,
  rule: StaffMatchRule | null | undefined,
): string | null {
  const label = staffMatchLabel(match, names);
  return label && rule && (match === "recognised" || match === "ambiguous") ? `${label} (by ${RULES[rule]})` : label;
}

/** The caller ID exactly as the phone system sent it, with its caller ID name. */
export function callerIdReceived(callerId: string | null | undefined, name: string | null | undefined): string | null {
  if (!callerId) return null;
  return name ? `${callerId} (${name})` : callerId;
}
