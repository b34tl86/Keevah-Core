import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { beforeAll, describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { renderPage } from "@/test/render";
import { useMarkReturned } from "./use-mark-returned";

function Probe() {
  const mark = useMarkReturned();
  return (
    <button type="button" onClick={() => void mark({ id: 5, tenant_id: 9 }).catch(() => undefined)}>
      go
    </button>
  );
}

describe("useMarkReturned", () => {
  // sonner captures the pointer on its toasts; jsdom has no pointer capture.
  beforeAll(() => {
    HTMLElement.prototype.setPointerCapture ??= () => undefined;
  });

  it("marks the call and offers Undo, which sends returned: false for the same organisation", async () => {
    const seen: string[] = [];
    server.use(
      http.post("/api/call-logs/5/returned", ({ request }) => {
        seen.push(`POST ${new URL(request.url).search}`);
        return new HttpResponse(null, { status: 204 });
      }),
      http.delete("/api/call-logs/5/returned", ({ request }) => {
        seen.push(`DELETE ${new URL(request.url).search}`);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderPage(<Probe />);
    await user.click(screen.getByRole("button", { name: "go" }));
    expect(await screen.findByText("Marked as returned")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(seen).toHaveLength(2));
    expect(seen).toEqual(["POST ?tenant_id=9", "DELETE ?tenant_id=9"]);
  });

  it("says so when the mark fails", async () => {
    server.use(http.post("/api/call-logs/5/returned", () => HttpResponse.json({ detail: "no" }, { status: 500 })));
    const { user } = renderPage(<Probe />);
    await user.click(screen.getByRole("button", { name: "go" }));
    expect(await screen.findByText("Couldn't mark it as returned. Try again.")).toBeInTheDocument();
  });

  it("says so when the undo fails", async () => {
    server.use(
      http.post("/api/call-logs/5/returned", () => new HttpResponse(null, { status: 204 })),
      http.delete("/api/call-logs/5/returned", () => HttpResponse.json({ detail: "no" }, { status: 500 })),
    );
    const { user } = renderPage(<Probe />);
    await user.click(screen.getByRole("button", { name: "go" }));
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Couldn't undo. Try again from the call's page.")).toBeInTheDocument();
  });
});
