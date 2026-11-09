import { http, HttpResponse } from "msw";
import { setActiveOrgId } from "@/auth/active-org";
import { server } from "@/test/msw";
import { exportUrl, markReturned } from "./api";

describe("call logs api", () => {
  it("marks a message returned in the call's own organisation", async () => {
    let seenTenant: string | null = null;
    server.use(
      http.post("/api/call-logs/101/returned", ({ request }) => {
        seenTenant = new URL(request.url).searchParams.get("tenant_id");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    setActiveOrgId(7);
    await markReturned(101, true, 12);
    expect(seenTenant).toBe("12");
  });

  it("exports in the organisation this tab is using", () => {
    setActiveOrgId(7);
    expect(exportUrl({ q: "acme" })).toBe("/api/call-logs/export?q=acme&tenant_id=7");
  });
});
