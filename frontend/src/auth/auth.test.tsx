import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { api } from "@/lib/api";
import { sessionFlag } from "@/lib/session";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { Me } from "@/types/api";
import { getActiveOrgId, setActiveOrgId } from "./active-org";
import { AuthProvider, useAuth } from "./auth";

const harbourline = { tenant_id: 9, tenant_name: "Harbourline Logistics", role: "owner" as const, role_name: "Owner", time_zone: "Asia/Dubai", extension: null };
const bluebay = { tenant_id: 11, tenant_name: "Bluebay Clinic", role: "staff" as const, role_name: "Staff", time_zone: "Europe/London", extension: null };

function twoOrgMe(): Me {
  const me = makeMe("owner");
  return {
    ...me,
    memberships: [bluebay, harbourline],
    active: { ...harbourline, capabilities: me.active!.capabilities, departments: null, appointments_enabled: true, branding: null },
    tenant_id: 9,
    tenant_name: "Harbourline Logistics",
  };
}

function Metrics() {
  const metrics = useQuery({ queryKey: ["metrics"], queryFn: () => api.get("/api/metrics") });
  return <p>{metrics.isSuccess ? "Metrics loaded" : "Loading metrics"}</p>;
}

function Page() {
  const { status } = useAuth();
  return status === "authenticated" ? <Metrics /> : <p>Signing in</p>;
}

describe("AuthProvider", () => {
  beforeEach(() => sessionFlag.set(true));

  it("refreshes me after a 403", async () => {
    let meCalls = 0;
    server.use(
      http.get("/auth/me", () => {
        meCalls += 1;
        return HttpResponse.json(makeMe("staff"));
      }),
      http.get("/api/metrics", () => HttpResponse.json({ detail: "Insufficient permissions" }, { status: 403 })),
    );
    renderPage(<Metrics />, { me: makeMe("staff") });
    await waitFor(() => expect(meCalls).toBe(1));
  });

  it("follows the server when me names another organisation", async () => {
    setActiveOrgId(7);
    server.use(http.get("/api/metrics", () => HttpResponse.json({})));
    renderPage(<Metrics />, { me: twoOrgMe() });
    await waitFor(() => expect(getActiveOrgId()).toBe(9));
  });

  it("never keeps an organisation for an operator", async () => {
    setActiveOrgId(7);
    server.use(http.get("/api/metrics", () => HttpResponse.json({})));
    renderPage(<Metrics />, { me: makeMe("super_admin") });
    await waitFor(() => expect(getActiveOrgId()).toBeNull());
  });

  it("sends tenant_id on the very first page request after me arrives", async () => {
    let meTenant: string | null = "unset";
    let metricsTenant: string | null = "unset";
    server.use(
      http.get("/auth/me", ({ request }) => {
        meTenant = new URL(request.url).searchParams.get("tenant_id");
        return HttpResponse.json(twoOrgMe());
      }),
      http.get("/api/metrics", ({ request }) => {
        if (metricsTenant === "unset") metricsTenant = new URL(request.url).searchParams.get("tenant_id");
        return HttpResponse.json({});
      }),
    );
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <Page />
        </AuthProvider>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Metrics loaded")).toBeInTheDocument();
    expect(meTenant).toBeNull(); // a fresh tab names none; the server chooses
    expect(metricsTenant).toBe("9");
  });
});
