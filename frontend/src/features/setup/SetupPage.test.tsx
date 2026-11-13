import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { createQueryClient } from "@/lib/query-client";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Me, Setup, SetupItem, Tenant, TestCall, TestCallStatus } from "@/types/api";
import { SetupPage } from "./SetupPage";

const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { path: "setup", element: <SetupPage /> },
      { path: "receptionist", element: <p>Voice and greeting page</p> },
      { path: "phone-system", element: <p>Phone system page</p> },
      { path: "knowledge", element: <p>Knowledge page</p> },
      { path: "organisations", element: <p>Organisations page</p> },
    ],
  },
  { path: "/call-logs/:id", element: <p>Call detail</p> },
];

const item = (key: string, label: string, done: boolean, link: string, extra: Partial<SetupItem> = {}): SetupItem => ({
  key, label, done, required: true, link, detail: null, ...extra,
});

/** As the API builds it: six required steps, four done, then the two optional ones. */
const CHECKLIST: Setup = {
  items: [
    item("wiring", "Phone system wiring entered", true, "/settings/phone-system#pbx"),
    item("pbx", "PBX connection tested", false, "/settings/phone-system#pbx", { detail: "The last connection test failed." }),
    item("receptionist", "Receptionist named, with a voice", true, "/settings/receptionist#receptionist"),
    item("departments", "At least one department added", true, "/settings/departments#departments"),
    item("email", "Call summaries can be emailed", true, "/settings/email-summaries#notifications"),
    item("test_call", "Test call completed", false, "/settings/setup#test-call"),
    item("hours", "Opening hours set", false, "/settings/hours#hours", { required: false }),
    item("knowledge", "Knowledge added", true, "/settings/knowledge", { required: false }),
  ],
  required_done: 4,
  required_total: 6,
};

const withTestCallDone: Setup = {
  ...CHECKLIST,
  items: CHECKLIST.items.map((i) => (i.key === "test_call" ? { ...i, done: true } : i)),
  required_done: 5,
};

const testCall = (status: TestCallStatus, overrides: Partial<TestCall> = {}): TestCall => ({
  id: 31,
  status,
  detail: null,
  target: "201",
  created_at: "2026-10-26T10:00:00",
  updated_at: "2026-10-26T10:00:05",
  call_log_id: null,
  ...overrides,
});

/**
 * Answers the page's requests. `sequence` is what each status poll answers, in turn (the last one repeats);
 * `later` is the checklist after the first time it's asked for. Returns what was asked and sent.
 */
function mockSetup({
  setup = CHECKLIST,
  later,
  tenant = makeTenant({ receptionist_name: "Sarah" }),
  recent = [],
  start,
  sequence = [],
}: {
  setup?: Setup;
  later?: Setup;
  tenant?: Tenant;
  recent?: TestCall[];
  start?: () => Response;
  sequence?: TestCall[];
} = {}) {
  const asked = { setup: 0, posts: [] as unknown[], polls: [] as string[], tenantIds: [] as string[] };
  server.use(
    http.get("/api/tenants/:id/setup", ({ params }) => {
      asked.tenantIds.push(String(params.id));
      return HttpResponse.json(asked.setup++ === 0 ? setup : (later ?? setup));
    }),
    http.get("/api/tenants/:id/test-calls", () => HttpResponse.json(recent)),
    http.post("/api/tenants/:id/test-calls", async ({ request }) => {
      asked.posts.push(await request.json());
      return start ? start() : HttpResponse.json(testCall("checking"), { status: 202 });
    }),
    http.get("/api/tenants/:id/test-calls/:testId", ({ params }) => {
      asked.polls.push(String(params.testId));
      return HttpResponse.json(sequence[Math.min(asked.polls.length - 1, sequence.length - 1)]);
    }),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-26T10:00:00", organisations: [] })),
  );
  return asked;
}

const renderSetup = (me: Me = makeMe("admin"), path = "/settings/setup") => renderRoutes(routes, { me, path });
const card = () => screen.getByRole("region", { name: "Test call" });
const numberField = () => within(card()).getByLabelText("Number or extension");
const ringButton = () => within(card()).getByRole("button", { name: "Ring this number" });

/** Each [word, label, detail?] in `region`'s list, in order, with its still dot before the word. */
function expectItems(region: HTMLElement, expected: Array<[string, string, string?]>) {
  const items = within(within(region).getByRole("list")).getAllByRole("listitem");
  expect(items).toHaveLength(expected.length);
  expected.forEach(([word, label, detail], i) => {
    const li = items[i]!;
    const state = within(li).getByText(word);
    expect(state.previousElementSibling).toHaveAttribute("aria-hidden", "true");
    expect(within(li).getByText(label)).toBeInTheDocument();
    if (detail) expect(within(li).getByText(detail)).toBeInTheDocument();
  });
}

describe("Setup: the checklist", () => {
  it("setup lists required then optional with dot + word", async () => {
    mockSetup();
    renderSetup();

    expect(await screen.findByRole("heading", { level: 1, name: "Setup" })).toBeInTheDocument();
    expect(
      await screen.findByText("What Acme Corp still needs before its receptionist is ready for real calls: 4 of 6 required steps done."),
    ).toBeInTheDocument();
    const required = screen.getByRole("region", { name: "Required" });
    const optional = screen.getByRole("region", { name: "Optional" });
    expect(required.compareDocumentPosition(optional) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expectItems(required, [
      ["Done", "Phone system wiring entered"],
      ["To do", "PBX connection tested", "The last connection test failed."],
      ["Done", "Receptionist named, with a voice"],
      ["Done", "At least one department added"],
      ["Done", "Call summaries can be emailed"],
      ["To do", "Test call completed"],
    ]);
    // Each label reads exactly as the API gave it: no stray quote or other character around it.
    expect(within(required).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "PBX connection tested", "Receptionist named, with a voice", "At least one department added",
      "Call summaries can be emailed", "Test call completed",
    ]); // the wiring step isn't a link for an admin
    expectItems(optional, [
      ["To do", "Opening hours set"],
      ["Done", "Knowledge added"],
    ]);
    // The menu says how far along it is, beside Setup.
    const setup = within(screen.getByRole("navigation", { name: "Settings" })).getByRole("link", { name: /^Setup/ });
    expect(setup).toHaveAttribute("aria-current", "page");
    expect(setup).toHaveTextContent(/4 of 6 required steps done$/);
  });

  it("asks again when you come back, so a step just done elsewhere shows Done", async () => {
    const pbxDone: Setup = {
      ...CHECKLIST,
      items: CHECKLIST.items.map((i) => (i.key === "pbx" ? { ...i, done: true, detail: null } : i)),
      required_done: 5,
    };
    const asked = mockSetup({ later: pbxDone });
    // The app's own client: everything else stays fresh for 30 s.
    const { router } = renderRoutes(routes, { me: makeMe("admin"), path: "/settings/setup", queryClient: createQueryClient() });
    const pbx = async () =>
      within(await screen.findByRole("region", { name: "Required" })).getByRole("link", { name: "PBX connection tested" }).closest("li");
    expect(await pbx()).toHaveTextContent("To do");

    // Test the PBX connection on Phone system, and come straight back.
    await act(() => router.navigate("/settings/phone-system#pbx"));
    await screen.findByText("Phone system page");
    await act(() => router.navigate("/settings/setup"));
    await waitFor(async () => expect(await pbx()).toHaveTextContent("Done"));
    expect(asked.setup).toBe(2);
  });

  it("says when everything required is done", async () => {
    mockSetup({
      setup: { ...CHECKLIST, items: CHECKLIST.items.map((i) => ({ ...i, done: true })), required_done: 6 },
    });
    renderSetup();

    expect(await screen.findByText("Acme Corp is ready for real calls: all 6 required steps are done.")).toBeInTheDocument();
  });

  it("each item links to where it's done", async () => {
    const asked = mockSetup({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    renderSetup(makeMe("super_admin"), "/settings/setup?tenant_id=9");

    const required = await screen.findByRole("region", { name: "Required" });
    const links = [...within(required).getAllByRole("link"), ...within(screen.getByRole("region", { name: "Optional" })).getAllByRole("link")];
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Phone system wiring entered", "/settings/phone-system?tenant_id=9#pbx"],
      ["PBX connection tested", "/settings/phone-system?tenant_id=9#pbx"],
      ["Receptionist named, with a voice", "/settings/receptionist?tenant_id=9#receptionist"],
      ["At least one department added", "/settings/departments?tenant_id=9#departments"],
      ["Call summaries can be emailed", "/settings/email-summaries?tenant_id=9#notifications"],
      ["Test call completed", "/settings/setup?tenant_id=9#test-call"],
      ["Opening hours set", "/settings/hours?tenant_id=9#hours"],
      ["Knowledge added", "/settings/knowledge?tenant_id=9"],
    ]);
    // The test call link lands on the card on this page.
    expect(document.getElementById("test-call")).toBe(card());
    expect(asked.tenantIds.every((id) => id === "9")).toBe(true);
  });

  it("an admin's links stay on their own organisation, and the wiring is left to the operator", async () => {
    mockSetup({
      setup: { ...CHECKLIST, items: CHECKLIST.items.map((i) => (i.key === "wiring" ? { ...i, done: false } : i)), required_done: 3 },
    });
    renderSetup();

    const required = await screen.findByRole("region", { name: "Required" });
    expect(within(required).queryByRole("link", { name: "Phone system wiring entered" })).not.toBeInTheDocument();
    expect(within(required).getByText("The operator enters this for you.")).toBeInTheDocument();
    expect(within(required).getByRole("link", { name: "PBX connection tested" })).toHaveAttribute("href", "/settings/phone-system#pbx");
    expect(within(required).getByRole("link", { name: "Test call completed" })).toHaveAttribute("href", "/settings/setup#test-call");
  });

  it("opens at the test call when the address says so", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    mockSetup();
    renderSetup(makeMe("admin"), "/settings/setup#test-call");

    await screen.findByRole("region", { name: "Test call" });
    await waitFor(() => expect(scroll.mock.contexts.map((el) => (el as Element).id)).toContain("test-call"));
  });
});

describe("Setup: the test call", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("a name ending in s takes only an apostrophe", async () => {
    mockSetup({ tenant: makeTenant({ name: "Bluebay Clinics", receptionist_name: "Sarah" }) });
    renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    expect(card()).toHaveTextContent("through Bluebay Clinics' own phone line.");
    expect(card()).toHaveTextContent("Bluebay Clinics' phone system to allow it.");
    expect(card()).not.toHaveTextContent("Clinics's");
  });

  it("test call card validates the number", async () => {
    const asked = mockSetup({ sequence: [testCall("ringing")] });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.click(ringButton());
    expect(await within(card()).findByText("Enter the number or extension to ring.")).toBeInTheDocument();
    expect(numberField()).toHaveAttribute("aria-invalid", "true");
    expect(numberField()).toHaveFocus();

    await user.type(numberField(), "20a1");
    await user.click(ringButton());
    const error = within(card()).getByText("Enter a number or extension: 2 to 20 digits, with a + in front if needed.");
    expect(numberField()).toHaveAccessibleDescription(expect.stringContaining(error.textContent!));
    expect(asked.posts).toEqual([]);

    // Spaces and dashes are how people write numbers; they're dropped before it's sent.
    await user.clear(numberField());
    await user.type(numberField(), "+971 50-123 4567");
    await user.click(ringButton());
    await waitFor(() => expect(asked.posts).toEqual([{ target: "+971501234567" }]));
    expect(numberField()).toHaveAttribute("aria-invalid", "false");
  });

  it("test call card shows Ringing → Answered → Talking to <name> → Finished", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = mockSetup({
      later: withTestCallDone,
      sequence: [testCall("ringing"), testCall("answered"), testCall("talking"), testCall("finished", { call_log_id: 555 })],
    });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.type(numberField(), "201");
    await user.click(ringButton());
    const status = within(card()).getByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("Ringing 201"));
    expect(asked.posts).toEqual([{ target: "201" }]);
    // One at a time: the button won't start another while this one is under way.
    expect(ringButton()).toHaveAttribute("aria-disabled", "true");
    await user.click(ringButton());
    expect(asked.posts).toHaveLength(1);
    expect(ringButton()).toHaveFocus();

    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Answered"));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Talking to Sarah"));
    // The step just reached grows in; the ones before it stay still.
    const dotOf = (step: string) => within(within(card()).getByRole("list", { name: "Test call steps" })).getByText(step).previousElementSibling!;
    expect(dotOf("Talking to Sarah")).toHaveClass("step-reached");
    expect(dotOf("Answered")).not.toHaveClass("step-reached");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Finished"));
    // Passing is the one beat in setup: the last dot pulses.
    expect(dotOf("Finished")).toHaveClass("step-passed");
    const read = within(card()).getByRole("link", { name: "Read the call" });
    expect(read).toHaveAttribute("href", "/call-logs/555");
    expect(read).toHaveTextContent(/^Read the call$/);
    // It must look like a link (the text around it is muted grey), not plain words.
    expect(read).toHaveClass("underline", "text-foreground");

    // Done: no more asking, and the checklist ticks the test call off.
    const polls = asked.polls.length;
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(asked.polls).toHaveLength(polls);
    expect(polls).toBe(4); // ringing, answered, talking, finished: every 2 s, and not again
    const required = screen.getByRole("region", { name: "Required" });
    await waitFor(() => expect(within(required).getByRole("link", { name: "Test call completed" }).closest("li")).toHaveTextContent("Done"));
    expect(ringButton()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("stops asking once you leave the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = mockSetup({ sequence: [testCall("ringing")] });
    const { user, router } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    await user.type(numberField(), "201");
    await user.click(ringButton());
    await waitFor(() => expect(within(card()).getByRole("status")).toHaveTextContent("Ringing"));

    await act(() => router.navigate("/settings/receptionist"));
    await screen.findByText("Voice and greeting page");
    const polls = asked.polls.length;
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(asked.polls).toHaveLength(polls);
  });

  it("stops asking about a test that no longer exists", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = mockSetup();
    server.use(
      http.get("/api/tenants/:id/test-calls/:testId", ({ params }) => {
        asked.polls.push(String(params.testId));
        return HttpResponse.json({ detail: "Test call not found" }, { status: 404 });
      }),
    );
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    await user.type(numberField(), "201");
    await user.click(ringButton());
    await waitFor(() => expect(asked.polls).toHaveLength(1));

    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(asked.polls).toHaveLength(1);
    expect(ringButton()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("shows the last test from an earlier visit without announcing it", async () => {
    mockSetup({ recent: [testCall("finished", { call_log_id: 555 })] });
    renderSetup();

    const region = await screen.findByRole("region", { name: "Test call" });
    // A time on its own says which clock it's on.
    expect(await within(region).findByText("Last test, to 201, 26 Oct 2026, 10:00 UTC")).toBeInTheDocument();
    expect(within(region).getByText("Finished")).toBeInTheDocument();
    expect(within(region).getByRole("status")).toBeEmptyDOMElement();
  });

  it("picks up a test that's under way when the page opens, and follows it to the end", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let recent = [testCall("talking")];
    const asked = mockSetup({ sequence: [testCall("talking"), testCall("finished", { call_log_id: 555 })] });
    server.use(http.get("/api/tenants/:id/test-calls", () => HttpResponse.json(recent)));
    renderSetup();

    const status = await within(await screen.findByRole("region", { name: "Test call" })).findByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("Talking to Sarah"));
    recent = [testCall("finished", { call_log_id: 555 })];
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Finished"));
    // Still the call being followed (announced), not turned into "the last test" once the list catches up.
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(status).toHaveTextContent("Finished");
    expect(within(card()).queryByText(/^Last test/)).not.toBeInTheDocument();
    expect(asked.polls).toEqual(["31", "31"]);
  });

  it("keeps asking about a picked-up test when its first status request fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const answers = [
      HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 }),
      HttpResponse.json(testCall("answered")),
    ];
    const asked = mockSetup({ recent: [testCall("ringing")] });
    server.use(
      http.get("/api/tenants/:id/test-calls/:testId", ({ params }) => {
        asked.polls.push(String(params.testId));
        return answers.length > 1 ? answers.shift()! : answers[0]!;
      }),
    );
    renderSetup();

    const status = await within(await screen.findByRole("region", { name: "Test call" })).findByRole("status");
    await waitFor(() => expect(asked.polls).toHaveLength(1));
    expect(status).toHaveTextContent("Ringing 201…");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Answered"));
    expect(asked.polls.length).toBeGreaterThan(1);
  });

  it("after its own test, follows another admin's test when the API says one is under way", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const theirs = testCall("ringing", { id: 40, target: "305" });
    let theirsEnded = false;
    let recent: TestCall[] = [];
    let starts = 0;
    const asked = mockSetup({
      start: () => {
        if (starts++ === 0) return HttpResponse.json(testCall("checking"), { status: 202 });
        recent = [theirs, testCall("finished")]; // another admin started one a moment ago
        return HttpResponse.json({ detail: "A test call is already in progress." }, { status: 409 });
      },
    });
    server.use(
      http.get("/api/tenants/:id/test-calls", () => HttpResponse.json(recent)),
      http.get("/api/tenants/:id/test-calls/:testId", ({ params }) => {
        asked.polls.push(String(params.testId));
        return HttpResponse.json(params.testId === "40" ? (theirsEnded ? { ...theirs, status: "finished" } : theirs) : testCall("finished"));
      }),
    );
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    await user.type(numberField(), "201");
    await user.click(ringButton());
    const status = within(card()).getByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("Finished"));

    await user.click(ringButton());
    expect(await within(card()).findByRole("alert")).toHaveTextContent("A test call is already in progress.");
    await waitFor(() => expect(status).toHaveTextContent("Ringing 305…"));
    await waitFor(() => expect(asked.polls).toContain("40"));
    expect(ringButton()).toHaveAttribute("aria-disabled", "true");
    // The alert explains the other test while it runs, and goes when it ends.
    expect(within(card()).getByRole("alert")).toHaveTextContent("A test call is already in progress.");
    theirsEnded = true;
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    await waitFor(() => expect(status).toHaveTextContent("Finished"));
    expect(within(card()).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("drops an old error once it starts following a test found under way", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let recent: TestCall[] = [];
    const asked = mockSetup({
      start: () => HttpResponse.json({ detail: "Up to 5 test calls an hour." }, { status: 429 }),
      sequence: [testCall("ringing", { id: 40, target: "305" })],
    });
    server.use(http.get("/api/tenants/:id/test-calls", () => HttpResponse.json(recent)));
    const { user, queryClient } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    await user.type(numberField(), "201");
    await user.click(ringButton());
    expect(await within(card()).findByRole("alert")).toHaveTextContent("Up to 5 test calls an hour.");

    // Another admin's test shows up (the list is asked again, as on returning to the tab).
    recent = [testCall("ringing", { id: 40, target: "305" })];
    await act(() => queryClient.invalidateQueries({ queryKey: ["setup", "test-calls"] }));
    await waitFor(() => expect(within(card()).getByRole("status")).toHaveTextContent("Ringing 305…"));
    expect(within(card()).queryByRole("alert")).not.toBeInTheDocument();
    // It follows that test: its status is asked for. Let the answer land before the page closes: closing it aborts a
    // request still on its way, and MSW, having already answered it, then throws "already handled" after the test.
    await waitFor(() => expect(asked.polls).toContain("40"));
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
  });

  it("talks of the receptionist when it has no name", async () => {
    mockSetup({ tenant: makeTenant({ receptionist_name: null }), recent: [testCall("talking")], sequence: [testCall("talking")] });
    renderSetup();

    const status = await within(await screen.findByRole("region", { name: "Test call" })).findByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("Talking to the receptionist"));
  });

  it("failed test shows the plain reason", async () => {
    mockSetup({ sequence: [testCall("failed", { detail: "Keevah's Asterisk refused to place the call." })] });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.type(numberField(), "201");
    await user.click(ringButton());
    const status = within(card()).getByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("Couldn't place the call"));
    expect(status).toHaveTextContent("Keevah's Asterisk refused to place the call.");
    expect(ringButton()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("a test nobody answered says so, with how long it rang", async () => {
    mockSetup({ sequence: [testCall("no_answer", { detail: "Nobody answered within 25 seconds." })] });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.type(numberField(), "201");
    await user.click(ringButton());
    const status = within(card()).getByRole("status");
    await waitFor(() => expect(status).toHaveTextContent("No answer"));
    expect(status).toHaveTextContent("Nobody answered within 25 seconds.");
  });

  it("409 in progress and 429 an hour shown inline", async () => {
    const answers = [
      HttpResponse.json({ detail: "A test call is already in progress." }, { status: 409 }),
      HttpResponse.json({ detail: "Up to 5 test calls an hour." }, { status: 429 }),
      HttpResponse.json({ detail: "Ask the operator to enter this organisation's phone wiring first." }, { status: 422 }),
    ];
    const asked = mockSetup({ start: () => answers.shift()! });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.type(numberField(), "201");
    await user.click(ringButton());
    expect(await within(card()).findByRole("alert")).toHaveTextContent("A test call is already in progress.");
    await user.click(ringButton());
    await waitFor(() => expect(within(card()).getByRole("alert")).toHaveTextContent("Up to 5 test calls an hour."));
    await user.click(ringButton());
    await waitFor(() =>
      expect(within(card()).getByRole("alert")).toHaveTextContent("Ask the operator to enter this organisation's phone wiring first."),
    );
    expect(asked.posts).toHaveLength(3);
    expect(asked.polls).toEqual([]);
  });

  it.each([
    [403, "Ask the platform operator to ring this number.", "+441632960123"],
    [422, "Test calls can't ring emergency numbers.", "999"],
  ])("the API's %i about the number is shown under it: %s", async (status, message, number) => {
    const answers = [
      () => HttpResponse.json({ detail: message }, { status }),
      () => HttpResponse.json(testCall("checking"), { status: 202 }),
    ];
    const asked = mockSetup({ start: () => answers.shift()!(), sequence: [testCall("ringing")] });
    const { user } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });

    await user.type(numberField(), number);
    await user.click(ringButton());

    // Inline, as the card's own check of the number is: on the field, which gets focus back to change it.
    expect(await within(card()).findByText(message)).toBeInTheDocument();
    expect(within(card()).getAllByText(message)).toHaveLength(1);
    expect(numberField()).toHaveAttribute("aria-invalid", "true");
    expect(numberField()).toHaveAccessibleDescription(expect.stringContaining(message));
    expect(numberField()).toHaveFocus();
    expect(asked.posts).toEqual([{ target: number }]);
    expect(asked.polls).toEqual([]);

    // Another number clears it.
    await user.clear(numberField());
    await user.type(numberField(), "201");
    await user.click(ringButton());
    await waitFor(() => expect(within(card()).getByRole("status")).toHaveTextContent("Ringing 201…"));
    expect(within(card()).queryByText(message)).not.toBeInTheDocument();
    expect(numberField()).toHaveAttribute("aria-invalid", "false");
  });

  it("tells an admin which numbers they can ring, and a super admin any number", async () => {
    mockSetup();
    const { unmount } = renderSetup();
    await screen.findByRole("region", { name: "Test call" });
    expect(numberField()).toHaveAccessibleDescription(
      expect.stringContaining(
        "An extension, like 201, or a UAE number, like 0501234567 or +971501234567. The platform operator can ring others.",
      ),
    );
    unmount();

    mockSetup();
    renderSetup(makeMe("super_admin"), "/settings/setup?tenant_id=7");
    await screen.findByRole("region", { name: "Test call" });
    expect(numberField()).toHaveAccessibleDescription(
      expect.stringContaining("An extension, like 201, or a full number, like +971501234567."),
    );
  });
});
