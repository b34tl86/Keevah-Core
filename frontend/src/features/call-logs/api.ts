import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { withActiveOrg } from "@/auth/active-org";
import { api, toQueryString } from "@/lib/api";
import type { CallLogDetail, CallLogFilters, CallLogPage, StaffShareMode } from "@/types/api";

export const CALL_LOGS_PAGE_SIZE = 25;

export const callLogKeys = {
  all: ["call-logs"] as const,
  list: (filters: CallLogFilters, page: number, pageSize: number) => ["call-logs", "list", filters, page, pageSize] as const,
  detail: (id: number | string) => ["call-logs", "detail", String(id)] as const,
  deliveries: (id: number | string) => ["call-logs", "detail", String(id), "deliveries"] as const,
};

export const callLogsQuery = (filters: CallLogFilters, page = 1, pageSize = CALL_LOGS_PAGE_SIZE) =>
  queryOptions({
    queryKey: callLogKeys.list(filters, page, pageSize),
    queryFn: ({ signal }) => api.get<CallLogPage>("/api/call-logs", { ...filters, page, page_size: pageSize }, signal),
    placeholderData: keepPreviousData,
  });

export const callLogQuery = (id: number | string) =>
  queryOptions({
    queryKey: callLogKeys.detail(id),
    queryFn: ({ signal }) => api.get<CallLogDetail>(`/api/call-logs/${encodeURIComponent(String(id))}`, undefined, signal),
    staleTime: 5 * 60_000, // a finished call doesn't change
  });

export type DeliveryKind = "summary" | "resend" | "share" | "transfer_notes" | "return_call" | "meeting_notes";
export type DeliveryResult = "sent" | "failed" | "not_sent";
/** Who an email was meant for: never the caller. Missing when nobody matched. */
export type DeliveryRecipient =
  | { type: "org" }
  | { type: "member"; id: number; name: string }
  | { type: "staff"; name: string }
  | { type: "department"; name: string };
export interface Delivery {
  at: string;
  kind: DeliveryKind;
  result: DeliveryResult;
  intended: DeliveryRecipient | null;
  /** The person who sent it; null when Keevah did. */
  by: string | null;
  /** Only for those who can read the audit log. */
  to?: string | null;
  reason?: string;
  /** The address isn't the recipient's today. */
  changed: boolean;
}

/** The emails sent, failed or skipped about a call, newest first. */
export const deliveriesQuery = (id: number | string) =>
  queryOptions({
    queryKey: callLogKeys.deliveries(id),
    queryFn: ({ signal }) => api.get<{ items: Delivery[] }>(`/api/call-logs/${encodeURIComponent(String(id))}/deliveries`, undefined, signal),
  });

/** Marks a message as returned (or, with `returned` false, as waiting again): calls.mark_returned. It names the
 * call's own organisation, which an operator must. */
export const markReturned = (id: number, returned: boolean, tenantId: number): Promise<void> =>
  returned
    ? api.post<void>(`/api/call-logs/${id}/returned`, undefined, { tenant_id: tenantId })
    : api.delete(`/api/call-logs/${id}/returned`, { tenant_id: tenantId });

/** Emails the call's summary to the organisation's recipient again (admins). 409 or 502 say why it wasn't sent. */
export const resendSummary = (id: number) => api.post<{ to: string }>(`/api/call-logs/${id}/email`);

export type SharePart = "details" | "summary" | "transcript";
export interface ShareRecipient {
  user_id: number;
  name: string;
  email: string;
  can_read_transcripts: boolean;
}
export interface ShareResult {
  sent: string[];
  failed: { email: string; reason: string }[];
}

/** The members of the call's organisation it can be emailed to (admins). */
export const shareRecipientsQuery = (id: number) =>
  queryOptions({
    queryKey: [...callLogKeys.detail(id), "recipients"] as const,
    queryFn: ({ signal }) => api.get<ShareRecipient[]>(`/api/call-logs/${id}/recipients`, undefined, signal),
  });

/** Someone on the organisation's staff directory a call can be emailed to: no Keevah account, so no transcript. */
export interface ShareStaffRecipient {
  /** Names them in a share: the server looks the address up itself. */
  key: string;
  name: string;
  email: string;
}

export type { StaffShareMode };
/** Why someone on the staff directory isn't offered (backend routers/call_logs.py STAFF_REASONS). */
export type StaffHiddenReason = "no_email" | "domain" | "public" | "member" | "not_ascii" | "off";

export interface ShareStaffRecipients {
  people: ShareStaffRecipient[];
  /** hidden.public, kept for older dashboards. */
  hidden_public: number;
  /** The organisation's setting (Settings → Staff directory → Who calls can be emailed to). */
  mode: StaffShareMode;
  /** How many on the staff directory were left out, by why; with people, they add up to the list. */
  hidden: Record<StaffHiddenReason, number>;
  /** Whether they can be sent the transcript (Settings → Staff directory); absent from an older server: no. */
  transcripts?: boolean;
}

/** The staff-directory people of the call's organisation it can be emailed to (admins). */
export const shareStaffRecipientsQuery = (id: number) =>
  queryOptions({
    queryKey: [...callLogKeys.detail(id), "staff-recipients"] as const,
    queryFn: ({ signal }) => api.get<ShareStaffRecipients>(`/api/call-logs/${id}/staff-recipients`, undefined, signal),
  });

/** At most this many people per share, members and staff-directory people together. */
export const SHARE_MAX = 10;

/** The 409 code when a staff-directory address changed after the dialog showed it. */
export const STAFF_EMAIL_CHANGED = "staff_email_changed";

/** Emails the chosen parts of a call to members and staff-directory people of its organisation; only over
 * encryption. Members are named by account and staff by key; a staff pick carries the address the dialog showed only
 * as a check (409 STAFF_EMAIL_CHANGED if it has changed), never as where the call goes. */
export const shareCall = (
  id: number,
  body: { user_ids: number[]; staff: { key: string; email: string }[] } & Record<SharePart, boolean>,
) => api.post<ShareResult>(`/api/call-logs/${id}/share`, body);

/** CSV download link for the current filters, in the organisation this tab is using: calls.export. */
export const exportUrl = (filters: CallLogFilters) => withActiveOrg(`/api/call-logs/export${toQueryString({ ...filters })}`);

/** A call's recording (#32): the player's source and the download link carry the organisation as a link does,
 * since an audio element and a link send no query of their own. */
export const recordingUrl = (id: number, download = false) =>
  withActiveOrg(`/api/call-logs/${id}/recording${download ? "/download" : ""}`);

/** Deletes the call's recording; the call's record stays. recordings.delete. */
export const deleteRecording = (id: number) => api.delete(`/api/call-logs/${id}/recording`);
