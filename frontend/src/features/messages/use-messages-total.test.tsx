import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { useMessagesTotal } from "./use-messages-total";

function Probe() {
  return <p data-testid="total">{String(useMessagesTotal())}</p>;
}

function serve(total = 12) {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/call-logs/messages", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: [], total });
    }),
  );
  return asked;
}

describe("useMessagesTotal", () => {
  it("asks for the active organisation's messages, and reads the total", async () => {
    const asked = serve();
    const { findByText } = renderPage(<Probe />, { me: makeMe("admin") });
    expect(await findByText("12")).toBeInTheDocument();
    expect(asked[0]?.get("tenant_id")).toBe("7");
    expect(asked[0]?.get("limit")).toBe("1");
  });

  it("asks for everyone's when an operator has no active organisation", async () => {
    const asked = serve();
    const { findByText } = renderPage(<Probe />, { me: makeMe("super_admin") });
    expect(await findByText("12")).toBeInTheDocument();
    expect(asked[0]?.has("tenant_id")).toBe(false);
  });

  it("makes no request without calls.view", async () => {
    const asked = serve();
    const me = withCaps(makeMe("admin"), { remove: ["calls.view"] });
    const { getByTestId } = renderPage(<Probe />, { me });
    await new Promise((r) => setTimeout(r, 50));
    expect(asked).toHaveLength(0);
    expect(getByTestId("total")).toHaveTextContent("null");
  });

  it("refetches every 60 s, but not while the tab is in the background", async () => {
    serve();
    const { findByText, queryClient } = renderPage(<Probe />, { me: makeMe("admin") });
    await findByText("12");
    const options = queryClient.getQueryCache().getAll().find((q) => q.queryKey.includes("messages"))!.observers[0]!.options;
    expect(options.refetchInterval).toBe(60_000);
    expect(options.refetchIntervalInBackground).toBe(false);
  });
});
