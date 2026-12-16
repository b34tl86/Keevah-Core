// Meetings (#57): "Add someone" on a live call: a colleague, a department or an outside number.
import { screen, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { withCaps } from "@/test/caps";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall, LiveCallOptions, MeetingChoices } from "@/types/api";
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
  can_send_to_fallback: false,
  fallback_extension: null,
  can_take: false,
  extension: null,
  can_meet: true,
  can_meet_outside: true,
  meetings_enabled: true,
  meeting_max_people: 6,
  destinations: [],
};

const CHOICES: MeetingChoices = {
  staff: [{ name: "Sara Ali", department: "Sales" }],
  departments: [{ key: "sales", name: "Sales" }],
  outside: true,
};

function mockApi(
  options: Partial<LiveCallOptions> = {},
  choices: Partial<MeetingChoices> = {},
  answer: [number, object] = [200, { result: "added", label: "Sara Ali" }],
  slow = false,
) {
  const posted: Array<{ url: URL; body: unknown }> = [];
  server.use(
    http.get("/api/live-calls/options", () => HttpResponse.json({ ...OPTIONS, ...options })),
    http.get("/api/live-calls/meeting-choices", () => HttpResponse.json({ ...CHOICES, ...choices })),
    http.post("/api/live-calls/:uuid/meeting/people", async ({ request }) => {
      if (slow) await delay(300);
      posted.push({ url: new URL(request.url), body: await request.json() });
      return HttpResponse.json(answer[1], { status: answer[0] });
    }),
  );
  return posted;
}

const me = () => makeMe("receptionist");
const renderDialog = (user = me()) => renderPage(<LiveCallDialog call={CALL} open onOpenChange={() => {}} />, { me: user });

/** The options have loaded once the Take call button's neighbour would have shown: wait a beat, then assert absence. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 80));

describe("Add someone", () => {
  it("is hidden without the meetings capability", async () => {
    mockApi();
    renderDialog(withCaps(me(), { remove: ["calls.meetings"] }));
    await screen.findByText("Call in progress. Details fill in as the receptionist learns them.");
    await settle();
    expect(screen.queryByRole("button", { name: "Add someone" })).not.toBeInTheDocument();
  });

  it("is hidden when meetings are off for the organisation", async () => {
    mockApi({ meetings_enabled: false });
    renderDialog();
    await screen.findByText("Call in progress. Details fill in as the receptionist learns them.");
    await settle();
    expect(screen.queryByRole("button", { name: "Add someone" })).not.toBeInTheDocument();
  });

  it("adds a colleague and says they joined", async () => {
    const posted = mockApi();
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.selectOptions(await screen.findByLabelText("Which colleague"), "Sara Ali");
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.url.pathname).toBe(`/api/live-calls/${CALL.call_uuid}/meeting/people`);
    expect(posted[0]!.url.searchParams.get("tenant_id")).toBe("7");
    expect(posted[0]!.body).toEqual({ kind: "staff", name: "Sara Ali" });
    expect(await screen.findByText("Sara Ali joined.")).toBeInTheDocument();
  });

  it("asks for notes at the start when Take notes is ticked, and says if Keeva couldn't join", async () => {
    const posted = mockApi({}, {}, [200, { result: "added", label: "Sara Ali", notes: "failed" }]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.selectOptions(await screen.findByLabelText("Which colleague"), "Sara Ali");
    await user.click(screen.getByRole("checkbox", { name: "Take notes" }));
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.body).toEqual({ kind: "staff", name: "Sara Ali", notes: true });
    expect(await screen.findByText("Sara Ali joined.")).toBeInTheDocument();
    expect(await screen.findByText("Keeva couldn't join. The meeting carries on.")).toBeInTheDocument();
  });

  it("offers no Take notes once the call is already a meeting", async () => {
    mockApi();
    const { user } = renderPage(<LiveCallDialog call={{ ...CALL, status: "meeting", meeting: { max_people: 6, people: [] } }} open onOpenChange={() => {}} />, { me: me() });
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await screen.findByLabelText("Which colleague");
    expect(screen.queryByRole("checkbox", { name: "Take notes" })).not.toBeInTheDocument();
  });

  it("says when they didn't answer", async () => {
    mockApi({}, {}, [200, { result: "no_answer", label: "Sara Ali" }]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.selectOptions(await screen.findByLabelText("Which colleague"), "Sara Ali");
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    expect(await screen.findByText("Sara Ali didn't answer.")).toBeInTheDocument();
  });

  it("adds a department by its key", async () => {
    const posted = mockApi({}, {}, [200, { result: "declined", label: "Sales" }]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.click(await screen.findByRole("radio", { name: "Department" }));
    await user.selectOptions(screen.getByLabelText("Which department"), "sales");
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]!.body).toEqual({ kind: "department", department: "sales" });
    expect(await screen.findByText("Sales said no.")).toBeInTheDocument();
  });

  it("offers the outside number only when the organisation allows it", async () => {
    mockApi({}, { outside: false });
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    expect(await screen.findByRole("radio", { name: "Colleague" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Outside number" })).not.toBeInTheDocument();
  });

  it("shows the server's message for an invalid number", async () => {
    mockApi({}, {}, [422, { detail: "That doesn't look like a UAE number." }]);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.click(await screen.findByRole("radio", { name: "Outside number" }));
    await user.type(screen.getByLabelText("Phone number"), "12");
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    expect(await screen.findByText("That doesn't look like a UAE number.")).toBeInTheDocument();
  });

  it("can be closed while ringing, the outcome still arrives, and a second add waits", async () => {
    const posted = mockApi({}, {}, [200, { result: "added", label: "Sara Ali" }], true);
    const { user } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    await user.selectOptions(await screen.findByLabelText("Which colleague"), "Sara Ali");
    await user.click(screen.getByRole("button", { name: "Call them in" }));
    expect(await screen.findByText(/Answer your phone first/)).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Close" })[0]!);
    expect(screen.queryByRole("dialog", { name: "Add someone" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add someone" })).toBeDisabled();
    expect(await screen.findByText("Sara Ali joined.")).toBeInTheDocument();
    expect(posted).toHaveLength(1);
  });

  it("is disabled while the call is being put through", async () => {
    mockApi();
    renderPage(<LiveCallDialog call={{ ...CALL, status: "transferring" }} open onOpenChange={() => {}} />, { me: me() });
    expect(await screen.findByRole("button", { name: "Add someone" })).toBeDisabled();
  });

  it("is disabled when someone else is putting the call through", async () => {
    mockApi();
    renderPage(<LiveCallDialog call={{ ...CALL, taken_by: "Alex Kim" }} open onOpenChange={() => {}} />, { me: me() });
    expect(await screen.findByRole("button", { name: "Add someone" })).toBeDisabled();
  });
});
