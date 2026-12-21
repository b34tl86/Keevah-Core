import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import type { AuditPage } from "./api";
import { PersonActivityPage } from "./PersonActivityPage";

function mock(last_active: string | null) {
  const seen: URLSearchParams[] = [];
  server.use(
    http.get("/api/audit-events/people/:id", ({ params }) =>
      HttpResponse.json({
        user_id: Number(params.id), email: "sara@acme.test", name: "Sara Ali",
        last_sign_in: new Date(Date.now() - 3 * 3_600_000).toISOString(), last_active,
      }),
    ),
    http.get("/api/audit-events", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      const page: AuditPage = { items: [], total: 0, page: 1, page_size: 50 };
      return HttpResponse.json(page);
    }),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 1, name: "Acme Corp" })])),
  );
  return seen;
}

describe("PersonActivityPage", () => {
  it("names the person, says when they were last seen and filters by them", async () => {
    const seen = mock(null);
    renderPage(<PersonActivityPage />, { path: "/audit/people/9", route: "/audit/people/:userId", me: makeMe("admin") });
    expect(await screen.findByRole("heading", { name: "Sara Ali" })).toBeInTheDocument();
    expect(screen.getByText(/Last signed in 3 hours ago/)).toBeInTheDocument();
    expect(screen.getByText(/Last active Never/)).toBeInTheDocument();
    await waitFor(() => expect(seen.at(-1)?.get("person")).toBe("9"));
  });
});
