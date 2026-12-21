// MSW handlers shared by the call-log tests. Every request a test makes needs one.
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeCallLog, makeCallLogDetail, makeTenant } from "@/test/render";
import type { CallLog, CallLogDetail, Tenant } from "@/types/api";

/** GET /api/call-logs. Returns each request's query params, in order. */
export function mockCallLogList(items: CallLog[] = [makeCallLog()], total = items.length) {
  const requests: URLSearchParams[] = [];
  server.use(
    http.get("/api/call-logs", ({ request }) => {
      const params = new URL(request.url).searchParams;
      requests.push(params);
      return HttpResponse.json({
        items,
        total,
        page: Number(params.get("page")),
        page_size: Number(params.get("page_size")),
      });
    }),
  );
  return requests;
}

/** GET /api/call-logs/:id. Pass a status to answer with an error instead. Returns the requested ids. The call's
 * appointments (GET /api/appointments?call_id=) are none, unless a test serves its own after this. */
export function mockCallLogDetail(detail: CallLogDetail | { status: number; detail?: string } = makeCallLogDetail()) {
  const ids: string[] = [];
  server.use(
    http.get("/api/appointments", () => HttpResponse.json({ items: [], total: 0, page: 1, page_size: 25 })),
    http.get("/api/call-logs/:id/deliveries", () => HttpResponse.json({ items: [] })),
    http.get("/api/call-logs/:id", ({ params }) => {
      ids.push(String(params.id));
      if ("status" in detail) return HttpResponse.json({ detail: detail.detail ?? "Error" }, { status: detail.status });
      return HttpResponse.json(detail);
    }),
  );
  return ids;
}

/** GET /api/tenants (super admins only). */
export function mockTenants(tenants: Tenant[] = [makeTenant(), makeTenant({ id: 8, name: "Globex", subdomain: "globex" })]) {
  server.use(http.get("/api/tenants", () => HttpResponse.json(tenants)));
}

export const listItemTexts = (list: HTMLElement) =>
  Array.from(list.querySelectorAll(":scope > li"), (li) => li.textContent?.trim());
