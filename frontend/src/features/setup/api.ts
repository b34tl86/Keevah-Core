// Setup: an organisation's checklist (what's done, what's missing, where to do it) and its test calls.
// Admins see their own organisation; a super admin names one. Viewers get 403 from the API and never ask.
import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { isStatus } from "@/lib/errors";
import type { Setup, TestCall, TestCallStatus } from "@/types/api";

/** Every test call followed for one organisation: the prefix of each one's key. */
const testCallPrefix = (tenantId: number) => ["setup", "test-call", tenantId] as const;

export const setupKeys = {
  all: ["setup"] as const,
  checklist: (tenantId: number) => ["setup", "checklist", tenantId] as const,
  testCalls: (tenantId: number) => ["setup", "test-calls", tenantId] as const,
  // Not under testCalls: refreshing the list mustn't ask about the followed test again.
  testCall: (tenantId: number, id: number) => [...testCallPrefix(tenantId), id] as const,
  testCallPrefix,
};

/** While a test is under way its status is asked for this often; once it has ended, never again. */
export const TEST_CALL_POLL_MS = 2_000;
const ACTIVE: ReadonlySet<TestCallStatus> = new Set(["checking", "ringing", "answered", "talking"]);
export const isActive = (test: Pick<TestCall, "status"> | null | undefined) => Boolean(test && ACTIVE.has(test.status));

/**
 * Shared by the Setup page and the dashboard's banner. Asked again each time either opens (staleTime 0): a step is
 * done on another page (a settings save, a PBX test, knowledge, the email server), and the endpoint is cheap.
 */
export const setupQuery = (tenantId: number) =>
  queryOptions({
    queryKey: setupKeys.checklist(tenantId),
    queryFn: ({ signal }) => api.get<Setup>(`/api/tenants/${tenantId}/setup`, undefined, signal),
    staleTime: 0,
  });

/** The latest few tests, newest first: picks up one still under way after a reload. */
export const testCallsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: setupKeys.testCalls(tenantId),
    queryFn: ({ signal }) => api.get<TestCall[]>(`/api/tenants/${tenantId}/test-calls`, { limit: 5 }, signal),
    staleTime: 0,
  });

/** One test, asked for every 2 s while it's under way and not again once it has ended (or has gone). */
export const testCallQuery = (tenantId: number, id: number) =>
  queryOptions({
    queryKey: setupKeys.testCall(tenantId, id),
    queryFn: ({ signal }) => api.get<TestCall>(`/api/tenants/${tenantId}/test-calls/${id}`, undefined, signal),
    staleTime: 0,
    refetchInterval: (query) =>
      !isStatus(query.state.error, 404) && isActive(query.state.data) ? TEST_CALL_POLL_MS : false,
  });

export const setupApi = {
  /** 202 with the new test ("checking"); 409 one is under way, 429 five this hour, 422 a plain reason. */
  startTestCall: (tenantId: number, target: string) => api.post<TestCall>(`/api/tenants/${tenantId}/test-calls`, { target }),
};

/** "/settings/phone-system#pbx" for a super admin's chosen organisation: "/settings/phone-system?tenant_id=9#pbx". */
export function scopedLink(link: string, tenantId: number | null): string {
  if (tenantId === null) return link;
  const hashAt = link.indexOf("#");
  const [path, hash] = hashAt === -1 ? [link, ""] : [link.slice(0, hashAt), link.slice(hashAt)];
  return `${path}${path.includes("?") ? "&" : "?"}tenant_id=${tenantId}${hash}`;
}
