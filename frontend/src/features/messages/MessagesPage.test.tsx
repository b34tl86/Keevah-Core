import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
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

  it("shows a message once when a refresh shifts the list between pages", async () => {
    const all = make(30);
    server.use(
      http.get("/api/call-logs/messages", ({ request }) => {
        const offset = Number(new URL(request.url).searchParams.get("offset") ?? 0);
        // A new voicemail arrived after page one: page two starts with page one's last row again.
        const items = offset === 0 ? all.slice(0, 25) : all.slice(24, 30);
        return HttpResponse.json({ items, total: 31 });
      }),
    );
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    await screen.findByText("Caller 1");
    await user.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(30));
    expect(screen.getAllByText("Caller 25")).toHaveLength(1);
  });

  it("keeps focus in the list after Mark as returned: the next row, then the list when none is left", async () => {
    let waiting = make(2);
    server.use(
      http.get("/api/call-logs/messages", () => HttpResponse.json({ items: waiting, total: waiting.length })),
      http.post("/api/call-logs/:id/returned", ({ params }) => {
        waiting = waiting.filter((m) => m.id !== Number(params.id));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    const first = (await screen.findByText("Caller 1")).closest("li")!;
    await user.click(within(first).getByRole("button", { name: "Mark as returned" }));
    await waitFor(() => expect(screen.queryByText("Caller 1")).not.toBeInTheDocument());
    const next = screen.getByRole("button", { name: "Mark as returned" });
    expect(next).toHaveAccessibleDescription("Caller 2");
    await waitFor(() => expect(next).toHaveFocus());

    await user.click(next);
    await screen.findByText("No messages to return.");
    await waitFor(() => expect(screen.getByRole("group", { name: "Messages to return" })).toHaveFocus());
  });

  it("tells the person when marking fails, and the row stays", async () => {
    serve(make(2));
    server.use(http.post("/api/call-logs/:id/returned", () => HttpResponse.json({ detail: "Nope" }, { status: 500 })));
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    const row = (await screen.findByText("Caller 1")).closest("li")!;
    const button = within(row).getByRole("button", { name: "Mark as returned" });
    await user.click(button);
    expect(await screen.findByText("Couldn't mark it as returned. Try again.")).toBeInTheDocument();
    expect(screen.getByText("Caller 1")).toBeInTheDocument();
    expect(button).toBeEnabled();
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

describe("MessagesPage on a phone", () => {
  const original = { width: window.innerWidth, matchMedia: window.matchMedia };
  beforeEach(() => {
    Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 375 });
    window.matchMedia = ((query: string) =>
      ({ matches: query === "(max-width: 767px)", media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList) as typeof window.matchMedia;
  });
  afterEach(() => {
    Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: original.width });
    window.matchMedia = original.matchMedia;
  });

  it("has Call back and Mark returned in each row's menu", async () => {
    serve(make(2));
    const { user } = renderPage(<MessagesPage />, { me: makeMe("admin") });
    await screen.findByText("Caller 1");
    await user.click(screen.getByRole("button", { name: "Actions for Caller 1" }));
    expect(await screen.findByRole("menuitem", { name: "Call back" })).toHaveAttribute("href", "tel:+971501234567");
    expect(screen.getByRole("menuitem", { name: "Mark returned" })).toBeInTheDocument();
  });
});

describe("Mark as returned tap target", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    serve(make(2));
    renderPage(<MessagesPage />, { me: makeMe("admin") });
    const buttons = await screen.findAllByRole("button", { name: "Mark as returned" });
    expect(buttons[0]!.classList.contains("min-h-11")).toBe(expected);
  });
});

describe("Call button tap target", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    serve(make(1));
    renderPage(<MessagesPage />, { me: makeMe("admin") });
    const call = await screen.findByRole("link", { name: /^Call \+971/ });
    expect(call.classList.contains("min-h-11")).toBe(expected);
  });
});
