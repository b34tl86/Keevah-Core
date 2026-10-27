// The reason for a call, in the same words everywhere: the dashboard, the call logs, the call sheet and Live calls.
import { humanize } from "./format";

/** What the receptionist records as the reason for a call (the intent), in plain words. */
const CALL_REASONS: Record<string, string> = {
  billing_inquiry: "Billing question",
  support_request: "Support",
  sales: "Sales",
  general: "General enquiry",
  other: "Something else",
  none: "No reason recorded",
};

/** The catch-alls, which lists put after the reasons however many calls they had. */
export const CATCH_ALL_REASONS = ["other", "none"];

/**
 * "billing_inquiry" -> "Billing question"; a reason with no label of its own as words ("callback_request" ->
 * "Callback request"); none at all -> "—".
 */
export const callReasonLabel = (code: string | null | undefined): string =>
  (code ? CALL_REASONS[code] : undefined) ?? humanize(code);
