// Settings → Webhooks and Settings → API tokens (#40): backend/routers/integrations.py.
import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

export type WebhookEvent =
  | "call.started"
  | "call.ended"
  | "message.taken"
  | "call.transferred"
  | "appointment.booked"
  | "appointment.rescheduled"
  | "appointment.cancelled";
export type TokenScope = "calls:read" | "messages:read" | "messages:write";

/** In the order the API documents them. */
export const EVENTS: Array<{ value: WebhookEvent; label: string }> = [
  { value: "call.started", label: "A call starts" },
  { value: "call.ended", label: "A call ends" },
  { value: "message.taken", label: "A caller leaves a message" },
  { value: "call.transferred", label: "A call is put through to staff" },
  { value: "appointment.booked", label: "An appointment is booked" },
  { value: "appointment.rescheduled", label: "An appointment is moved" },
  { value: "appointment.cancelled", label: "An appointment is cancelled" },
];

export const SCOPES: Array<{ value: TokenScope; label: string; hint: string }> = [
  { value: "calls:read", label: "Read calls", hint: "Calls with their summaries and action items." },
  { value: "messages:read", label: "Read messages", hint: "Messages callers left, waiting or returned." },
  { value: "messages:write", label: "Mark messages returned", hint: "Tick off a message once someone rang back." },
];

export const eventLabel = (value: string) => EVENTS.find((e) => e.value === value)?.label ?? (value === "webhook.test" ? "Test" : value);
export const scopeLabel = (value: string) => SCOPES.find((s) => s.value === value)?.label ?? value;

export interface Webhook {
  id: number;
  url: string;
  description: string;
  events: WebhookEvent[];
  include_transcript: boolean;
  is_active: boolean;
  /** Why Keevah switched it off; null when it's on, or someone switched it off. */
  disabled_reason: string | null;
  consecutive_failures: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  created_at: string;
  created_by: string | null;
}

export interface WebhookInput {
  url: string;
  description: string;
  events: WebhookEvent[];
  include_transcript: boolean;
}

export interface WebhookDelivery {
  id: number;
  event: string;
  event_id: string;
  status: "pending" | "delivered" | "failed";
  attempts: number;
  next_attempt_at: string | null;
  last_status_code: number | null;
  last_error: string | null;
  last_duration_ms: number | null;
  history: Array<{ at: string; status_code: number | null; duration_ms: number; error: string | null }>;
  created_at: string;
  delivered_at: string | null;
}

export interface ApiToken {
  id: number;
  name: string;
  /** kv_ and the token's first part: enough to tell tokens apart, never enough to use one. */
  prefix: string;
  scopes: TokenScope[];
  expires_at: string | null;
  created_at: string;
  created_by: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface ApiTokenInput {
  name: string;
  scopes: TokenScope[];
  expires_in_days: 30 | 90 | 365 | null;
}

export const integrationKeys = {
  webhooks: (tenantId: number) => ["webhooks", tenantId] as const,
  deliveries: (tenantId: number, webhookId: number) => ["webhooks", tenantId, webhookId, "deliveries"] as const,
  tokens: (tenantId: number) => ["api-tokens", tenantId] as const,
};

const base = (tenantId: number) => `/api/tenants/${tenantId}`;

export const webhooksQuery = (tenantId: number) =>
  queryOptions({
    queryKey: integrationKeys.webhooks(tenantId),
    queryFn: ({ signal }) => api.get<Webhook[]>(`${base(tenantId)}/webhooks`, undefined, signal),
  });

export const deliveriesQuery = (tenantId: number, webhookId: number) =>
  queryOptions({
    queryKey: integrationKeys.deliveries(tenantId, webhookId),
    queryFn: ({ signal }) =>
      api.get<WebhookDelivery[]>(`${base(tenantId)}/webhooks/${webhookId}/deliveries`, undefined, signal),
    // Something waiting to be sent: look again shortly, so a test shows its result without a reload.
    refetchInterval: (query) => (query.state.data?.some((d) => d.status === "pending") ? 5000 : false),
  });

export const tokensQuery = (tenantId: number) =>
  queryOptions({
    queryKey: integrationKeys.tokens(tenantId),
    queryFn: ({ signal }) => api.get<ApiToken[]>(`${base(tenantId)}/api-tokens`, undefined, signal),
  });

export const webhookApi = {
  create: (tenantId: number, body: WebhookInput) =>
    api.post<Webhook & { secret: string }>(`${base(tenantId)}/webhooks`, body),
  update: (tenantId: number, id: number, body: Partial<WebhookInput> & { is_active?: boolean }) =>
    api.patch<Webhook>(`${base(tenantId)}/webhooks/${id}`, body),
  remove: (tenantId: number, id: number) => api.delete(`${base(tenantId)}/webhooks/${id}`),
  rotate: (tenantId: number, id: number) => api.post<{ secret: string }>(`${base(tenantId)}/webhooks/${id}/secret`),
  test: (tenantId: number, id: number) => api.post<WebhookDelivery>(`${base(tenantId)}/webhooks/${id}/test`),
  resend: (tenantId: number, id: number, deliveryId: number) =>
    api.post<WebhookDelivery>(`${base(tenantId)}/webhooks/${id}/deliveries/${deliveryId}/resend`),
};

export const tokenApi = {
  create: (tenantId: number, body: ApiTokenInput) =>
    api.post<ApiToken & { token: string }>(`${base(tenantId)}/api-tokens`, body),
  revoke: (tenantId: number, id: number) => api.delete(`${base(tenantId)}/api-tokens/${id}`),
};
