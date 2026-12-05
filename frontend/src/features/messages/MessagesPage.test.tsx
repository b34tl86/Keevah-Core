import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { Message } from "@/features/dashboard/api";
import { MessagesPage } from "./MessagesPage";
import { badgeText } from "./use-messages-total";

const make = (n: number): Message[] =>
  Array.from({ length: n }, (_, i) => ({
    id: i + 1,
    tenant_id: 7,
    caller_id: "+971501234567",
    caller_name: `Caller ${i + 1}`,
    caller_company: null,
    callback_number: null,
    voicemail_message: `Message ${i + 1}`,
    started_at: "2026-10-20T12:40:00",
  }));

function serve(all: Message[]) {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/call-logs/messages", ({ request }) => {
      const q = new URL(request.url).searchParams;
      asked.push(q);
      const offset = Number(q.get("offset") ?? 0);
      const limit = Number(q.get("limit") ?? 5);
      return HttpResponse.json({ items: all.slice(offset, offset + limit), total: all.length });
    }),
  );
  return asked;
}

// Sonner's toasts capture the pointer on press, which jsdom doesn't implement.
beforeAll(() => {
  Element.prototype.setPointerCapture ??= () => {};
  Element.prototype.releasePointerCapture ??= () => {};
});

describe("MessagesPage", () => {
  it("lists 25 then loads more", async () => {
    const asked = serve(make(30));
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    await screen.findByText("Caller 1");
    expect(screen.getAllByRole("listitem")).toHaveLength(25);
    expect(asked[0]?.get("tenant_id")).toBe("7");

    await user.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(30));
    expect(asked.at(-1)?.get("offset")).toBe("25");
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("marks a message returned with undo", async () => {
    serve(make(2));
    const calls: string[] = [];
    server.use(
      http.post("/api/call-logs/:id/returned", ({ params, request }) => {
        calls.push(`POST ${params.id} ${new URL(request.url).searchParams.get("tenant_id")}`);
        return new HttpResponse(null, { status: 204 });
      }),
      http.delete("/api/call-logs/:id/returned", ({ params }) => {
        calls.push(`DELETE ${params.id}`);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    const row = (await screen.findByText("Caller 1")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Mark as returned" }));
    await screen.findByText("Marked as returned");
    expect(calls).toEqual(["POST 1 7"]);

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toEqual(["POST 1 7", "DELETE 1"]));
  });

  it("shows the empty state", async () => {
    serve([]);
    renderPage(<MessagesPage />, { me: makeMe("admin") });
    expect(await screen.findByText("No messages to return.")).toBeInTheDocument();
  });
});

describe("badgeText", () => {
  it("caps at 99+", () => {
    expect(badgeText(5)).toBe("5");
    expect(badgeText(99)).toBe("99");
    expect(badgeText(100)).toBe("99+");
  });
});
