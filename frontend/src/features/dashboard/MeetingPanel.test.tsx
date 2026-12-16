// Meetings (#57): the panel on a live call that has become a meeting.
import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall, LiveCallOptions, LivePerson } from "@/types/api";
import { LiveCallDialog } from "./LiveCallDialog";

const PEOPLE: LivePerson[] = [
  { id: "c1", label: "Jane Doe", kind: "caller", state: "in", joined_at: "2026-11-09T10:00:00", user_id: null },
  { id: "a1", label: "Rae Reception", kind: "staff", state: "in", joined_at: "2026-11-09T10:42:00", user_id: 1 },
  { id: "b2", label: "Sara Ali", kind: "staff", state: "ringing", joined_at: null, user_id: 9 },
];

const meeting = (people: LivePerson[] = PEOPLE, max_people = 6, notes = false): LiveCall => ({
  call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
  tenant_id: 7,
  caller_id: "+971501234567",
  caller_name: "Jane Doe",
  status: "meeting",
  started_at: "2026-11-09T10:00:00",
  meeting: { asked_by: "Rae Reception", started_at: "2026-11-09T10:42:00", max_people, people, notes },
});

const OPTIONS: LiveCallOptions = {
  allow_live_transfer: true,
  can_send_to_fallback: true,
  fallback_extension: "100",
  can_take: true,
  extension: "204",
  can_meet: true,
  can_meet_outside: false,
  meetings_enabled: true,
  meeting_max_people: 6,
  destinations: [],
};

function mockApi(options: Partial<LiveCallOptions> = {}, notesAnswer?: [number, object]) {
  const calls: Array<{ method: string; url: URL }> = [];
  const record =
    (method: string, body: object) =>
    ({ request }: { request: Request }) => {
      calls.push({ method, url: new URL(request.url) });
      return HttpResponse.json(body);
    };
  server.use(
    http.get("/api/live-calls/options", () => HttpResponse.json({ ...OPTIONS, ...options })),
    http.get("/api/live-calls/meeting-choices", () => HttpResponse.json({ staff: [], departments: [], outside: false })),
    http.delete("/api/live-calls/:uuid/meeting/people/:id", record("DELETE", { result: "dropped" })),
    http.post("/api/live-calls/:uuid/meeting/leave", record("LEAVE", { result: "left" })),
    http.post("/api/live-calls/:uuid/meeting/end", record("END", { result: "ended" })),
    http.post("/api/live-calls/:uuid/meeting/notes", async ({ request }) => {
      const body = (await request.json()) as { on: boolean };
      calls.push({ method: body.on ? "NOTES_ON" : "NOTES_OFF", url: new URL(request.url) });
      return notesAnswer ? HttpResponse.json(notesAnswer[1], { status: notesAnswer[0] }) : HttpResponse.json({ result: body.on ? "started" : "stopped" });
    }),
  );
  return calls;
}

const renderDialog = (call: LiveCall) =>
  renderPage(<LiveCallDialog call={call} open onOpenChange={() => {}} />, { me: makeMe("receptionist") });

describe("Meeting panel", () => {
  it("lists the people with their states and counts those in", async () => {
    mockApi();
    renderDialog(meeting());
    const list = await screen.findByRole("list", { name: "People in the meeting" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Jane Doe");
    expect(items[1]).toHaveTextContent("Joined 10:42");
    expect(items[2]).toHaveTextContent("Sara Ali");
    expect(items[2]).toHaveTextContent("Ringing");
    expect(screen.getAllByText("Meeting · 2 people").length).toBeGreaterThan(0);
  });

  it("drops a person", async () => {
    const calls = mockApi();
    const { user } = renderDialog(meeting());
    const drop = await screen.findByRole("button", { name: "Drop Sara Ali" });
    expect(drop).toHaveClass("min-h-11");
    await user.click(drop);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]!.method).toBe("DELETE");
    expect(calls[0]!.url.pathname).toMatch(/\/meeting\/people\/b2$/);
    expect(calls[0]!.url.searchParams.get("tenant_id")).toBe("7");
  });

  it("shows Leave only for my own person", async () => {
    const calls = mockApi();
    const { user } = renderDialog(meeting());
    const leave = await screen.findByRole("button", { name: "Leave" });
    expect(leave).toHaveClass("min-h-11");
    expect(screen.getAllByRole("button", { name: "Leave" })).toHaveLength(1);
    await user.click(leave);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]!.method).toBe("LEAVE");
  });

  it("does not offer Leave to someone who is not in the meeting", async () => {
    mockApi();
    renderDialog(meeting(PEOPLE.map((p) => (p.user_id === 1 ? { ...p, user_id: 5 } : p))));
    await screen.findByRole("button", { name: "Drop Rae Reception" });
    expect(screen.queryByRole("button", { name: "Leave" })).not.toBeInTheDocument();
  });

  it("asks before ending the meeting", async () => {
    const calls = mockApi();
    const { user } = renderDialog(meeting());
    const end = await screen.findByRole("button", { name: "End meeting" });
    expect(end).toHaveClass("min-h-11");
    await user.click(end);
    expect(calls).toHaveLength(0);
    const sure = await screen.findByRole("alertdialog");
    await user.click(within(sure).getByRole("button", { name: "End meeting" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]!.method).toBe("END");
  });

  it("disables Add someone when the meeting is full", async () => {
    mockApi();
    renderDialog(meeting(PEOPLE, 3));
    const add = await screen.findByRole("button", { name: "Add someone" });
    expect(add).toBeDisabled();
    expect(screen.getByText("This meeting is full.")).toBeInTheDocument();
  });

  it("offers Drop on the caller too", async () => {
    mockApi();
    renderDialog(meeting());
    expect(await screen.findByRole("button", { name: "Drop Jane Doe" })).toBeInTheDocument();
  });

  it("is a list to read without the meetings permission", async () => {
    mockApi({ can_meet: false });
    renderDialog(meeting());
    await screen.findByRole("list", { name: "People in the meeting" });
    await new Promise((resolve) => setTimeout(resolve, 80));
    for (const name of [/^Drop /, "Leave", "End meeting"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });

  it("switches notes on with a switch, and says so when Keeva is taking them", async () => {
    const calls = mockApi();
    const { user } = renderDialog(meeting());
    const toggle = await screen.findByRole("switch", { name: "Take notes" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveClass("min-h-11");
    expect(screen.queryByText("Keeva is taking notes")).not.toBeInTheDocument();
    await user.click(toggle);
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(["NOTES_ON"]));
    expect(calls[0]!.url.pathname).toMatch(/\/meeting\/notes$/);
    expect(calls[0]!.url.searchParams.get("tenant_id")).toBe("7");
  });

  it("names the switch by the words shown beside it (label in name)", async () => {
    mockApi();
    renderDialog(meeting());
    const toggle = await screen.findByRole("switch", { name: "Take notes" });
    expect(toggle).not.toHaveAttribute("aria-label");
    const label = document.getElementById(toggle.getAttribute("aria-labelledby")!);
    expect(label).toHaveTextContent("Take notes");
    expect(label).toBeVisible();
  });

  it("shows Keeva is taking notes, and switches them off", async () => {
    const calls = mockApi();
    const { user } = renderDialog(meeting(PEOPLE, 6, true));
    expect(await screen.findByText("Keeva is taking notes")).toBeInTheDocument();
    const toggle = await screen.findByRole("switch", { name: "Take notes" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await user.click(toggle);
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(["NOTES_OFF"]));
  });

  it("says Keeva couldn't join when starting notes fails, and the meeting carries on", async () => {
    mockApi({}, [409, { detail: "Keeva couldn't join. The meeting carries on." }]);
    const { user } = renderDialog(meeting());
    await user.click(await screen.findByRole("switch", { name: "Take notes" }));
    expect(await screen.findByText("Keeva couldn't join. The meeting carries on.")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Take notes" })).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("button", { name: "End meeting" })).toBeInTheDocument();
  });

  it("is only a line to read without the meetings permission", async () => {
    mockApi({ can_meet: false });
    renderDialog(meeting(PEOPLE, 6, true));
    expect(await screen.findByText("Keeva is taking notes")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("has no Take call or Send to fallback", async () => {
    mockApi();
    renderDialog(meeting());
    await screen.findByRole("button", { name: "End meeting" });
    expect(screen.queryByRole("button", { name: /Take call/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Send to fallback/ })).not.toBeInTheDocument();
  });
});
