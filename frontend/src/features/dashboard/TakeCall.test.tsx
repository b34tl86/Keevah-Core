// Issue #17: "Take call" puts a call in progress through to the person's own extension, asking for one first if they
// have none, and only where the organisation allows live transfers.
import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall, LiveCallOptions } from "@/types/api";
import { LiveCallDialog } from "./LiveCallDialog";

const CALL: LiveCall = {
  call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
  tenant_id: 7,
  caller_id: "+971501234567",
  caller_name: "Jane Doe",
  status: "in_progress",
  started_at: "2026-11-09T10:00:00",
};

const OPTIONS: LiveCallOptions = {
  allow_live_transfer: true,
  can_send_to_fallback: true,
  fallback_extension: "100",
  can_take: true,
  extension: "204",
  destinations: [],
};

function mockApi(options: Partial<LiveCallOptions> = {}, answers: Array<object | [number, object]> = [{ result: "put_through", extension: "204" }]) {
  const taken: URL[] = [];
  const saved: unknown[] = [];
  server.use(
    http.get("/api/live-calls/options", () => HttpResponse.json({ ...OPTIONS, ...options })),
    http.post("/api/live-calls/:uuid/take", ({ request }) => {
      taken.push(new URL(request.url));
      const answer = answers[Math.min(taken.length - 1, answers.length - 1)]!;
      return Array.isArray(answer) ? HttpResponse.json(answer[1], { status: answer[0] }) : HttpResponse.json(answer);
    }),
    http.put("/auth/organisations/:id/extension", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json(makeMe("receptionist"));
    }),
  );
  return { taken, saved };
}

const renderDialog = (call: LiveCall = CALL) =>
  renderPage(<LiveCallDialog call={call} open onOpenChange={() => {}} />, { me: makeMe("receptionist") });

describe("Take call", () => {
  it("rings the person's own extension and says when the caller is through", async () => {
    const { taken } = mockApi();
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take call (ext 204)" }));
    await waitFor(() => expect(taken).toHaveLength(1));
    expect(taken[0]!.pathname).toBe(`/api/live-calls/${CALL.call_uuid}/take`);
    expect(taken[0]!.searchParams.get("tenant_id")).toBe("7");
    expect(await screen.findByText("The caller is through to you on extension 204")).toBeInTheDocument();
  });

  it("asks for an extension when there is none, saves it, then takes the call", async () => {
    const { taken, saved } = mockApi({ extension: null });
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take call" }));
    const field = await screen.findByLabelText("Your extension");
    await user.type(field, "abc");
    await user.click(screen.getByRole("button", { name: "Save and take call" }));
    expect(await screen.findByText("Use digits only, like 204.")).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "204");
    await user.click(screen.getByRole("button", { name: "Save and take call" }));
    await waitFor(() => expect(taken).toHaveLength(1));
    expect(saved).toEqual([{ extension: "204" }]);
  });

  it("asks for an extension when the server says there is none", async () => {
    mockApi({}, [[409, { detail: { code: "no_extension", message: "Add your extension first." } }]]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take call (ext 204)" }));
    expect(await screen.findByLabelText("Your extension")).toBeInTheDocument();
  });

  it("says who already took it", async () => {
    mockApi({}, [[409, { detail: "Already taken by Alex Kim." }]]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take call (ext 204)" }));
    expect(await screen.findByText("Already taken by Alex Kim.")).toBeInTheDocument();
  });

  it("says when nobody answered", async () => {
    mockApi({}, [{ result: "no_answer", extension: "204" }]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take call (ext 204)" }));
    expect(await screen.findByText(/wasn't answered\. Keeva is back with the caller/)).toBeInTheDocument();
  });

  it("is hidden when live transfers are off or the person can't take calls", async () => {
    mockApi({ can_take: false, can_send_to_fallback: false, allow_live_transfer: false });
    renderDialog();
    await screen.findByRole("dialog", { name: "Jane Doe" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("button", { name: /Take call/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
  });

  it("is disabled while someone else is putting the call through", async () => {
    mockApi();
    renderDialog({ ...CALL, taken_by: "Alex Kim" });
    expect(await screen.findByRole("button", { name: "Take call (ext 204)" })).toBeDisabled();
  });
});
