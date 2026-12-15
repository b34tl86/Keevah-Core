// Issue #16: "Send to fallback" on a call in progress, behind a confirmation, only where the organisation allows it.
import { screen, waitFor, within } from "@testing-library/react";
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
  can_take: false,
  extension: null,
  destinations: [],
};

function mockApi(options: Partial<LiveCallOptions> = {}, answer: object | number = { result: "put_through", extension: "100" }) {
  const sent: URL[] = [];
  server.use(
    http.get("/api/live-calls/options", () => HttpResponse.json({ ...OPTIONS, ...options })),
    http.post("/api/live-calls/:uuid/transfer-fallback", ({ request }) => {
      sent.push(new URL(request.url));
      return typeof answer === "number"
        ? HttpResponse.json({ detail: "Keeva is already putting this call through, or it's ending." }, { status: answer })
        : HttpResponse.json(answer);
    }),
  );
  return sent;
}

const renderDialog = (call: LiveCall = CALL, role: "admin" | "viewer" = "admin") =>
  renderPage(<LiveCallDialog call={call} open onOpenChange={() => {}} />, { me: makeMe(role) });

describe("Send to fallback", () => {
  it("asks first, then sends the call to the fallback extension", async () => {
    const sent = mockApi();
    const { user } = renderDialog();

    await user.click(await screen.findByRole("button", { name: "Send to fallback" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Send this call to the fallback extension?" });
    expect(confirm).toHaveTextContent("connected once someone answers");
    await user.click(within(confirm).getByRole("button", { name: "Send to 100" }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]!.pathname).toBe(`/api/live-calls/${CALL.call_uuid}/transfer-fallback`);
    expect(sent[0]!.searchParams.get("tenant_id")).toBe("7");
    expect(await screen.findByText("The caller is through to extension 100")).toBeInTheDocument();
  });

  it("can be called off at the question", async () => {
    const sent = mockApi();
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Send to fallback" }));
    await user.click(await screen.findByRole("button", { name: "Keep with Keeva" }));
    expect(sent).toEqual([]);
  });

  it("says when nobody answered, and that Keeva has the caller again", async () => {
    mockApi({}, { result: "no_answer", extension: "100" });
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Send to fallback" }));
    await user.click(await screen.findByRole("button", { name: "Send to 100" }));
    expect(await screen.findByText(/Nobody answered extension 100\. Keeva is back with the caller/)).toBeInTheDocument();
  });

  it("shows the reason when it can't be done", async () => {
    mockApi({}, 409);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Send to fallback" }));
    await user.click(await screen.findByRole("button", { name: "Send to 100" }));
    expect(await screen.findByText(/already putting this call through/)).toBeInTheDocument();
  });

  it("isn't offered when the organisation hasn't turned it on, or has no fallback", async () => {
    mockApi({ allow_live_transfer: false, can_send_to_fallback: false });
    const { unmount } = renderDialog();
    await screen.findByRole("dialog", { name: "Jane Doe" });
    await new Promise((resolve) => setTimeout(resolve, 50)); // the organisation's settings have answered
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
    unmount();

    mockApi({ can_send_to_fallback: false, fallback_extension: null });
    renderDialog();
    await screen.findByRole("dialog", { name: "Jane Doe" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
  });

  it("isn't offered to staff", async () => {
    mockApi({ can_send_to_fallback: false, fallback_extension: null });
    renderDialog(CALL, "viewer");
    await screen.findByRole("dialog", { name: "Jane Doe" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
  });

  it("isn't offered when the fallback is your own extension, as it would only be a second Take call", async () => {
    mockApi({ extension: "100", can_take: true });
    renderDialog();
    await screen.findByRole("button", { name: "Take call" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
  });

  it("says who is already putting the call through", async () => {
    mockApi();
    renderDialog({ ...CALL, taken_by: "Alex Kim" });
    expect(await screen.findByRole("button", { name: "Send to fallback" })).toBeDisabled();
    expect(screen.getByText("Alex Kim is putting this call through.")).toBeInTheDocument();
    expect(screen.getByText("Being put through by").nextElementSibling).toHaveTextContent("Alex Kim");
  });
});
