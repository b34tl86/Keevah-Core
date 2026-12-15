import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router";
import { AuthProvider, ME_KEY } from "@/auth/auth";
import { ConfirmProvider } from "@/components/common/confirm";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { createQueryClient } from "@/lib/query-client";
import { routes as appRoutes } from "@/router";
import { server, testFile, uploadedFileName } from "@/test/msw";
import { withCaps } from "@/test/caps";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { AskAnswer, Knowledge, KnowledgeNote, KnowledgeSource, Me, Tenant } from "@/types/api";
import { pollInterval } from "./api";
import { KnowledgePage } from "./KnowledgePage";

// As in the app: the page lives inside the one Settings area, with its menu.
const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { path: "knowledge", element: <KnowledgePage /> },
      { path: "reception", element: <p>Reception page</p> },
      { path: "users", element: <p>Users page</p> },
      { path: "organisations", element: <p>Organisations page</p> },
    ],
  },
];

const HOUR = 3_600_000;
/** A naive-UTC timestamp, as the API sends them, `ms` before now. */
const before = (ms: number) => new Date(Date.now() - ms).toISOString().slice(0, 19);

function makeSource(overrides: Partial<KnowledgeSource> = {}): KnowledgeSource {
  return {
    id: 1,
    kind: "document",
    title: "X-Series catalogue 2026.pdf",
    url: null,
    file_name: "X-Series catalogue 2026.pdf",
    bytes: 2_516_582,
    status: "partial",
    status_detail: "Couldn't read page 7 (an image)",
    is_reading: false,
    pages_read: 41,
    pages_skipped: 1,
    added_by_name: "Ada Admin",
    created_at: "2026-10-24T09:00:00",
    updated_at: "2026-10-24T09:01:00",
    read_at: "2026-10-24T09:01:00",
    ...overrides,
  };
}

const LINK = makeSource({
  id: 2,
  kind: "link",
  title: "acme.ae/products",
  url: "https://acme.ae/products",
  file_name: null,
  bytes: 0,
  status: "ready",
  status_detail: "Read 31 pages · 2 skipped",
  pages_read: 31,
  pages_skipped: 2,
  read_at: "2026-10-24T10:15:00",
});

function makeNote(overrides: Partial<KnowledgeNote> = {}): KnowledgeNote {
  return {
    id: 3,
    text: "The showroom is closed on Fridays.",
    status: "ready",
    status_detail: null,
    added_by_name: "Ada Admin",
    created_at: "2026-10-23T12:00:00",
    updated_at: "2026-10-23T12:00:00",
    ...overrides,
  };
}

function sample(): Knowledge {
  return {
    summary: { documents: 1, pages: 31, links: 1, notes: 1, last_change_at: before(2 * HOUR + 60_000) },
    sources: [makeSource(), LINK],
    notes: [makeNote()],
    questions: [
      {
        id: 5,
        text: "Does the X-200 come in stainless steel?",
        times_asked: 3,
        last_asked_at: "2026-10-22T08:00:00",
        last_outcome: "transferred",
      },
    ],
    has_knowledge: true,
  };
}

const EMPTY: Knowledge = {
  summary: { documents: 0, pages: 0, links: 0, notes: 0, last_change_at: null },
  sources: [],
  notes: [],
  questions: [],
  has_knowledge: false,
};

interface Call {
  method: string;
  path: string;
  tenantId: string | null;
  body?: unknown;
}

/**
 * A stateful fake of the knowledge API: every call is recorded, and writes change what the next GET returns.
 * Tests override single endpoints with server.use() after calling this.
 */
function mockKnowledge(initial: Knowledge = sample(), { tenant = makeTenant({ receptionist_name: "Sarah" }) }: { tenant?: Tenant } = {}) {
  let state: Knowledge = structuredClone(initial);
  const calls: Call[] = [];
  const record = (request: Request, body?: unknown) => {
    const url = new URL(request.url);
    calls.push({ method: request.method, path: url.pathname, tenantId: url.searchParams.get("tenant_id"), body });
  };
  let nextId = 100;
  server.use(
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-25T10:00:00", organisations: [] })),
    http.get("/api/knowledge", ({ request }) => {
      record(request);
      return HttpResponse.json(state);
    }),
    http.post("/api/knowledge/documents", async ({ request }) => {
      const name = (await uploadedFileName(request)) ?? "";
      record(request, name);
      const doc = makeSource({ id: nextId++, title: name, file_name: name, bytes: 1_000, status: "reading", is_reading: true, status_detail: null, pages_read: 0, pages_skipped: 0 });
      state = { ...state, sources: [doc, ...state.sources] };
      return HttpResponse.json(doc, { status: 201 });
    }),
    http.delete("/api/knowledge/sources/:id", ({ request, params }) => {
      record(request);
      state = { ...state, sources: state.sources.filter((s) => s.id !== Number(params.id)) };
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("/api/knowledge/sources/:id/pages", ({ request }) => {
      record(request);
      return HttpResponse.json([
        { id: 11, locator: "https://acme.ae/products/x200", title: "X-200", status: "read", reason: null, warning: null, has_text: true },
        { id: 12, locator: "https://acme.ae/products/x200.pdf", title: null, status: "skipped", reason: "PDF link", warning: null, has_text: false },
      ]);
    }),
    http.get("/api/knowledge/sources/:id/pages/:pageId/text", ({ request }) => {
      record(request);
      return HttpResponse.json({
        locator: "https://acme.ae/products/x200",
        title: "X-200",
        text: "The X-200\nCareers: Email our recruitment team (hr@acme.ae)",
      });
    }),
    http.post("/api/knowledge/links", async ({ request }) => {
      const body = (await request.json()) as { url: string };
      record(request, body);
      const link = makeSource({ ...LINK, id: nextId++, url: body.url, title: body.url.split("://")[1]!, status: "reading", is_reading: true, status_detail: "Reading… 3 of about 6 pages", pages_read: 3, pages_skipped: 0, read_at: null });
      state = { ...state, sources: [...state.sources, link] };
      return HttpResponse.json(link, { status: 201 });
    }),
    http.post("/api/knowledge/links/:id/update", ({ request, params }) => {
      record(request);
      state = {
        ...state,
        sources: state.sources.map((s) => (s.id === Number(params.id) ? { ...s, is_reading: true, status_detail: "Updating… 0 of about 31 pages" } : s)),
      };
      return HttpResponse.json({ status: "reading" }, { status: 202 });
    }),
    http.post("/api/knowledge/notes", async ({ request }) => {
      const body = (await request.json()) as { text: string; question_id?: number };
      record(request, body);
      const note = makeNote({ id: nextId++, text: body.text });
      state = { ...state, notes: [note, ...state.notes], questions: state.questions.filter((q) => q.id !== body.question_id) };
      return HttpResponse.json(note, { status: 201 });
    }),
    http.put("/api/knowledge/notes/:id", async ({ request, params }) => {
      const body = (await request.json()) as { text: string };
      record(request, body);
      state = { ...state, notes: state.notes.map((n) => (n.id === Number(params.id) ? { ...n, text: body.text } : n)) };
      return HttpResponse.json(state.notes.find((n) => n.id === Number(params.id)));
    }),
    http.delete("/api/knowledge/notes/:id", ({ request, params }) => {
      record(request);
      state = { ...state, notes: state.notes.filter((n) => n.id !== Number(params.id)) };
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("/api/knowledge/questions/:id/dismiss", ({ request, params }) => {
      record(request);
      state = { ...state, questions: state.questions.filter((q) => q.id !== Number(params.id)) };
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("/api/knowledge/ask", async ({ request }) => {
      record(request, await request.json());
      return HttpResponse.json<AskAnswer>({
        answer: "Yes: the X-200 comes in stainless steel and brushed aluminium.",
        sources: [{ title: "X-Series catalogue 2026.pdf", locator: "page 14", kind: "document", text: "The X-200 comes in stainless steel." }],
        found: true,
        ms: 1400,
      });
    }),
  );
  return {
    calls,
    writes: () => calls.filter((c) => c.method !== "GET"),
    update: (change: (k: Knowledge) => Knowledge) => {
      state = change(state);
    },
  };
}

async function renderKnowledge({ me = makeMe("admin"), path }: { me?: Me; path?: string } = {}) {
  const utils = renderRoutes(routes, { me, path: path ?? "/settings/knowledge" });
  await screen.findByRole("heading", { level: 1, name: "Knowledge" });
  await screen.findByRole("region", { name: "Documents" });
  return utils;
}

/** The tab each part sits under: asking for the part opens its tab, as a person would. */
const TAB_OF: Record<string, RegExp> = { Documents: /^Documents/, "URL links": /^Links/, Notes: /^Notes/ };
const region = (name: string | RegExp) => {
  const tab = typeof name === "string" ? TAB_OF[name] : undefined;
  // Only when it is closed: pressing the open tab would take the focus a test is looking for.
  const trigger = tab ? screen.queryByRole("tab", { name: tab }) : null;
  if (trigger && trigger.getAttribute("aria-selected") !== "true") fireEvent.mouseDown(trigger, { button: 0 });
  return screen.getByRole("region", { name });
};
const QUESTIONS = /questions? to answer$/;
/** Opens the page title's "?" and returns what it says: the rules the receptionist follows. */
async function howItAnswers(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "More about Knowledge" }));
  return screen.getByRole("dialog");
}
/** The list item in `container` whose text includes `text`. */
function itemWith(container: HTMLElement, text: string): HTMLElement {
  const item = within(container)
    .getAllByRole("listitem")
    .find((li) => li.textContent?.includes(text));
  if (!item) throw new Error(`No list item with "${text}"`);
  return item;
}

afterEach(() => {
  vi.useRealTimers();
});

describe("KnowledgePage", () => {
  it("an admin sees the summary, documents, links, notes and questions", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();

    expect(
      screen.getByText(
        "What Sarah knows about Acme Corp and answers callers from: 1 document, 31 pages from 1 URL link and 1 note. Last change 2 hours ago.",
      ),
    ).toBeInTheDocument();

    // The Settings menu lists it with the receptionist's pages, between AI notice and Appointments.
    const menu = screen.getByRole("navigation", { name: "Settings" });
    const labels = within(menu).getAllByRole("link").map((a) => a.textContent);
    expect(labels.slice(0, 6)).toEqual(["Setup", "Branding", "Voice and greeting", "AI notice", "Knowledge", "Appointments"]);
    expect(within(menu).getByRole("link", { name: "Knowledge" })).toHaveAttribute("aria-current", "page");

    expect(region("Ask Keevah")).toBeInTheDocument();

    const table = within(region("Documents")).getByRole("table", { name: "Documents" });
    expect(within(table).getAllByRole("columnheader").map((th) => th.textContent)).toEqual([
      "Document",
      "Status",
      "Pages",
      "Added",
      "Actions",
    ]);
    const doc = within(table).getByRole("row", { name: /X-Series catalogue 2026\.pdf/ });
    expect(within(doc).getByText("2.4 MB")).toBeInTheDocument();
    expect(within(doc).getByText("Read with gaps")).toBeInTheDocument();
    expect(within(doc).getByText("Couldn't read page 7 (an image)")).toBeInTheDocument();
    expect(within(doc).getByText("41")).toBeInTheDocument();
    expect(within(doc).getByText("24 Oct 2026 · Ada Admin")).toBeInTheDocument();
    expect(within(doc).getByRole("button", { name: "Remove X-Series catalogue 2026.pdf" })).toHaveAttribute("data-variant", "destructive");
    expect(within(region("Documents")).getByLabelText("Upload a document")).toHaveAttribute("accept", ".pdf,.docx");

    const link = itemWith(region("URL links"), "acme.ae/products");
    expect(within(link).getByRole("link", { name: /acme\.ae\/products/ })).toHaveAttribute("href", "https://acme.ae/products");
    expect(within(link).getByText("Ready")).toBeInTheDocument();
    expect(within(link).getByText("Read 31 pages · 2 skipped")).toBeInTheDocument();
    expect(within(link).getByRole("button", { name: "Update acme.ae/products" })).toBeInTheDocument();
    expect(within(link).getByRole("button", { name: "Remove acme.ae/products" })).toBeInTheDocument();

    const note = itemWith(region("Notes"), "The showroom is closed on Fridays.");
    expect(within(note).getByText("Ada Admin · 23 Oct 2026")).toBeInTheDocument();
    expect(within(note).getByRole("button", { name: /^Edit/ })).toBeInTheDocument();
    expect(within(note).getByRole("button", { name: /^Remove/ })).toBeInTheDocument();
    expect(within(region("Notes")).getByText("Up to 1,000 characters each and 100 in all.")).toBeVisible();
    await user.click(within(region("Notes")).getByRole("button", { name: "More about Notes" }));
    expect(screen.getByText(/A note wins over documents and URL links/)).toBeInTheDocument();
    await user.keyboard("{Escape}");

    const question = itemWith(region(QUESTIONS), "Does the X-200 come in stainless steel?");
    expect(within(question).getByText("“Does the X-200 come in stainless steel?”")).toBeInTheDocument();
    expect(within(question).getByText("Asked 3 times · last on 22 Oct 2026 · put through to staff")).toBeInTheDocument();
    expect(within(question).getByRole("button", { name: "Answer" })).toBeInTheDocument();
    expect(within(question).getByRole("button", { name: /^Dismiss/ })).toBeInTheDocument();

    // The four rules sit behind the page title's "?", not in a card of their own.
    expect(screen.queryByRole("region", { name: "How Sarah uses this" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "More about Knowledge" }));
    const how = screen.getByRole("dialog");
    expect(within(how).getByText("How Sarah uses this")).toBeInTheDocument();
    expect(within(how).getByText(/never from general knowledge/)).toBeInTheDocument();
    expect(within(how).getByText(/let me check that for you/)).toBeInTheDocument();
    expect(
      within(how).getByText("A sales question it can't answer is offered a colleague (press 0)."),
    ).toBeInTheDocument();
    expect(within(how).getByText("Nothing here is ever shared with another organisation.")).toBeInTheDocument();
  });

  it("is read only for someone who can view knowledge but not edit it", async () => {
    mockKnowledge();
    await renderKnowledge({ me: withCaps(makeMe("manager"), { remove: ["knowledge.edit"] }) });
    expect(region("Notes")).toBeInTheDocument();
    for (const name of ["Upload a document", "Add a URL link", "Add a note", "Answer", "Dismiss"]) {
      expect(screen.queryByText(name)).not.toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: /^(Remove|Update|Edit)\b/ })).not.toBeInTheDocument();
  });

  it("shows one kind of material at a time, and answering a question opens Notes", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();
    await screen.findByRole("tab", { name: "Documents 1" });
    expect(screen.getByRole("region", { name: "Documents" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Notes" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Links 1" }));
    expect(screen.getByRole("region", { name: "URL links" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Documents" })).not.toBeInTheDocument();

    await user.click(within(screen.getByRole("region", { name: "1 question to answer" })).getByRole("button", { name: "Answer" }));
    expect(screen.getByRole("tab", { name: "Notes 1" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("textbox", { name: "Note" })).toHaveFocus();
  });

  it("says plainly when nothing has been added yet", async () => {
    mockKnowledge(EMPTY);
    await renderKnowledge();
    expect(
      screen.getByText("Nothing here yet. Upload a document, add a URL link or write a note, and Sarah can answer callers from it."),
    ).toBeInTheDocument();
  });

  it("names the receptionist plainly when the organisation hasn't named one", async () => {
    mockKnowledge(sample(), { tenant: makeTenant({ receptionist_name: null }) });
    const { user } = await renderKnowledge();
    expect(screen.getByText(/^What the receptionist knows about Acme Corp/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "More about Knowledge" }));
    expect(within(screen.getByRole("dialog")).getByText("How the receptionist uses this")).toBeInTheDocument();
  });

  it("uploading a document posts multipart and shows Reading… then Ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    document.cookie = "csrf_token=tok-1; path=/";
    const api = mockKnowledge(EMPTY);
    let contentType: string | null = null;
    let csrf: string | null = null;
    let gets = 0;
    server.use(
      http.get("/api/knowledge", () => {
        gets += 1;
        // The first GET is before the upload; the next says it is being read; after that it is read.
        if (gets === 1) return HttpResponse.json(EMPTY);
        const doc = makeSource({ id: 100, title: "Price list.pdf", file_name: "Price list.pdf", bytes: 120_000, pages_read: gets === 2 ? 0 : 4, pages_skipped: 0, status_detail: null, status: gets === 2 ? "reading" : "ready", is_reading: gets === 2 });
        return HttpResponse.json({ ...EMPTY, summary: { ...EMPTY.summary, documents: 1 }, sources: [doc] });
      }),
      http.post("/api/knowledge/documents", async ({ request }) => {
        contentType = request.headers.get("Content-Type");
        csrf = request.headers.get("X-CSRF-Token");
        const name = (await uploadedFileName(request)) ?? "";
        api.calls.push({ method: "POST", path: "/api/knowledge/documents", tenantId: "7", body: name });
        return HttpResponse.json(makeSource({ id: 100, title: name, status: "reading", is_reading: true }), { status: 201 });
      }),
    );
    const { user } = await renderKnowledge();

    const input = within(region("Documents")).getByLabelText("Upload a document");
    await user.upload(input, testFile(["%PDF-1.7"], "Price list.pdf", "application/pdf"));

    expect(contentType).toMatch(/^multipart\/form-data; boundary=/);
    expect(csrf).toBe("tok-1");
    expect(api.writes()).toEqual([{ method: "POST", path: "/api/knowledge/documents", tenantId: "7", body: "Price list.pdf" }]);
    const row = await within(region("Documents")).findByRole("row", { name: /Price list\.pdf/ });
    expect(within(row).getByText("Reading…")).toBeInTheDocument();
    expect(within(region("Documents")).getByRole("status")).toHaveTextContent("Price list.pdf uploaded.");

    // While something is being read the page asks again every 3 seconds.
    await act(() => vi.advanceTimersByTimeAsync(3_000));
    expect(await within(row).findByText("Ready")).toBeInTheDocument();
    expect(within(row).queryByText("Reading…")).not.toBeInTheDocument();
  });

  it("a bad file type shows the API's message", async () => {
    mockKnowledge();
    server.use(
      http.post("/api/knowledge/documents", () =>
        HttpResponse.json({ detail: "Upload a PDF or Word (.docx) file." }, { status: 415 }),
      ),
    );
    await renderKnowledge();
    // The picker only offers PDF and Word; a browser can still be told to send anything.
    const user = userEvent.setup({ applyAccept: false });

    const input = within(region("Documents")).getByLabelText("Upload a document");
    await user.upload(input, testFile(["hello"], "notes.txt", "text/plain"));

    const message = await within(region("Documents")).findByText("Upload a PDF or Word (.docx) file.");
    expect(message).toHaveAttribute("role", "alert");
    expect(input).toHaveAccessibleDescription(/Upload a PDF or Word \(\.docx\) file\./);
    expect(input).toHaveAttribute("aria-invalid", "true");
  });

  it("refuses a document over 20 MB before sending it", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();
    const big = testFile(["x"], "Huge.pdf", "application/pdf");
    Object.defineProperty(big, "size", { value: 21 * 1024 * 1024 });

    await user.upload(within(region("Documents")).getByLabelText("Upload a document"), big);

    expect(await within(region("Documents")).findByText("Documents can be up to 20 MB.")).toBeInTheDocument();
    expect(api.writes()).toEqual([]);
  });

  it("removing a document asks first", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();
    const remove = screen.getByRole("button", { name: "Remove X-Series catalogue 2026.pdf" });

    await user.click(remove);
    let dialog = await screen.findByRole("alertdialog", { name: "Remove X-Series catalogue 2026.pdf?" });
    expect(within(dialog).getByText("Sarah stops answering from it.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(api.writes()).toEqual([]);

    await user.click(remove);
    dialog = await screen.findByRole("alertdialog", { name: "Remove X-Series catalogue 2026.pdf?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(screen.queryByRole("row", { name: /X-Series catalogue/ })).not.toBeInTheDocument());
    expect(api.writes()).toEqual([{ method: "DELETE", path: "/api/knowledge/sources/1", tenantId: "7", body: undefined }]);
  });

  it("adding a URL link and updating it", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();
    const links = region("URL links");

    // An address typed without https:// gets it.
    await user.type(within(links).getByLabelText("Web address"), "acme.ae/support");
    await user.click(within(links).getByRole("button", { name: "Add a URL link" }));

    const added = await waitFor(() => itemWith(links, "acme.ae/support"));
    expect(within(added).getByText("Reading…")).toBeInTheDocument();
    // The word says Reading… once; the line beneath gives the progress.
    expect(within(added).getByText("3 of about 6 pages")).toBeInTheDocument();
    expect(within(links).getByLabelText("Web address")).toHaveValue("");

    await user.click(within(itemWith(links, "acme.ae/products")).getByRole("button", { name: "Update acme.ae/products" }));
    await waitFor(() => expect(within(itemWith(links, "acme.ae/products")).getByText("Reading…")).toBeInTheDocument());
    // The word says Reading… once; the line beneath keeps only the progress.
    expect(within(itemWith(links, "acme.ae/products")).getByText("0 of about 31 pages")).toBeInTheDocument();
    expect(within(itemWith(links, "acme.ae/products")).queryByText(/Updating…/)).not.toBeInTheDocument();

    expect(api.writes()).toEqual([
      { method: "POST", path: "/api/knowledge/links", tenantId: "7", body: { url: "https://acme.ae/support" } },
      { method: "POST", path: "/api/knowledge/links/2/update", tenantId: "7", body: undefined },
    ]);
  });

  it("shows a link's refusal under the control that was used", async () => {
    mockKnowledge();
    server.use(
      http.post("/api/knowledge/links", () =>
        HttpResponse.json({ detail: "This organisation already has 10 links" }, { status: 409 }),
      ),
      http.post("/api/knowledge/links/:id/update", () =>
        HttpResponse.json({ detail: "This link is still being read" }, { status: 409 }),
      ),
    );
    const { user } = await renderKnowledge();
    const links = region("URL links");

    const field = within(links).getByLabelText("Web address");
    await user.type(field, "https://acme.ae/blog");
    await user.click(within(links).getByRole("button", { name: "Add a URL link" }));
    expect(await within(links).findByText("This organisation already has 10 links")).toBeInTheDocument();
    expect(field).toHaveAccessibleDescription(/already has 10 links/);
    expect(field).toHaveValue("https://acme.ae/blog");

    const item = itemWith(links, "acme.ae/products");
    await user.click(within(item).getByRole("button", { name: "Update acme.ae/products" }));
    expect(await within(item).findByText("This link is still being read")).toBeInTheDocument();
  });

  it("lists a link's pages with the reason any wasn't read", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(within(itemWith(region("URL links"), "acme.ae/products")).getByRole("button", { name: /See the pages/ }));
    const sheet = await screen.findByRole("dialog", { name: "Pages from acme.ae/products" });
    expect(await within(sheet).findByText("X-200")).toBeInTheDocument();
    expect(within(sheet).getByText("acme.ae/products/x200")).toBeInTheDocument();
    const skipped = within(sheet).getByText("acme.ae/products/x200.pdf").closest("li")!;
    expect(within(skipped).getByText("Not read")).toBeInTheDocument();
    expect(within(skipped).getByText("PDF link")).toBeInTheDocument();
  });

  it("View text shows what was read from a page, contact details included", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(within(itemWith(region("URL links"), "acme.ae/products")).getByRole("button", { name: "See the pages and text from acme.ae/products" }));
    const sheet = await screen.findByRole("dialog", { name: "Pages from acme.ae/products" });
    const read = (await within(sheet).findByText("X-200")).closest("li")!;
    const view = within(read).getByRole("button", { name: "View the text read from X-200" });
    expect(view).toHaveAttribute("aria-expanded", "false");
    // A skipped page has no text to show.
    const skipped = within(sheet).getByText("acme.ae/products/x200.pdf").closest("li")!;
    expect(within(skipped).queryByRole("button", { name: /text/ })).not.toBeInTheDocument();

    await user.click(view);
    const text = await within(read).findByRole("region", { name: "Text read from X-200" });
    expect(text).toHaveTextContent("Careers: Email our recruitment team (hr@acme.ae)");
    expect(within(read).getByRole("button", { name: "Hide the text read from X-200" })).toHaveAttribute("aria-expanded", "true");
    expect(api.calls.map((c) => c.path)).toContain("/api/knowledge/sources/2/pages/11/text");
    expect(within(sheet).getByText(/Only pages beneath the link are read/)).toBeInTheDocument();
  });

  it("flags a page that looks built by JavaScript, and asks for an update where no text was kept", async () => {
    mockKnowledge();
    server.use(
      http.get("/api/knowledge/sources/:id/pages", () =>
        HttpResponse.json([
          { id: 21, locator: "https://acme.ae/products/app", title: "App", status: "read", reason: null, warning: "Little text found: this page may be built with JavaScript, which Keevah can't run", has_text: true },
          { id: 22, locator: "https://acme.ae/products/old", title: "Old", status: "read", reason: null, warning: null, has_text: false },
        ]),
      ),
    );
    const { user } = await renderKnowledge();

    await user.click(within(itemWith(region("URL links"), "acme.ae/products")).getByRole("button", { name: /See the pages/ }));
    const sheet = await screen.findByRole("dialog", { name: "Pages from acme.ae/products" });
    const app = (await within(sheet).findByText("App")).closest("li")!;
    expect(within(app).getByText("Little text")).toBeInTheDocument();
    expect(within(app).getByText(/may be built with JavaScript/)).toBeInTheDocument();
    const old = within(sheet).getByText("Old").closest("li")!;
    expect(within(old).getByText("Update the link to see the text read from this page.")).toBeInTheDocument();
    expect(within(old).queryByRole("button")).not.toBeInTheDocument();
  });

  it("closing the pages puts focus back on the link's See the pages", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();
    const seePages = within(itemWith(region("URL links"), "acme.ae/products")).getByRole("button", { name: /See the pages/ });

    await user.click(seePages);
    await screen.findByRole("dialog", { name: "Pages from acme.ae/products" });
    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(seePages).toHaveFocus();
  });

  it("answering a question with a note hides it and posts question_id", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(
      within(itemWith(region(QUESTIONS), "stainless steel")).getByRole("button", { name: "Answer" }),
    );
    const notes = region("Notes");
    const box = within(notes).getByRole("textbox", { name: "Note" });
    expect(box).toHaveFocus();
    expect(box).toHaveValue("");
    expect(within(notes).getByText("“Does the X-200 come in stainless steel?”")).toBeInTheDocument();
    expect(box).toHaveAccessibleDescription(/0 \/ 1,000 characters/);

    await user.type(box, "Yes, in stainless steel and brushed aluminium.");
    expect(box).toHaveAccessibleDescription(/46 \/ 1,000 characters/);
    await user.click(within(notes).getByRole("button", { name: "Save note" }));

    await waitFor(() =>
      expect(within(region(QUESTIONS)).queryByText(/stainless steel\?/)).not.toBeInTheDocument(),
    );
    expect(itemWith(region("Notes"), "Yes, in stainless steel and brushed aluminium.")).toBeInTheDocument();
    expect(api.writes()).toEqual([
      {
        method: "POST",
        path: "/api/knowledge/notes",
        tenantId: "7",
        body: { text: "Yes, in stainless steel and brushed aluminium.", question_id: 5 },
      },
    ]);
  });

  it("dismissing a question hides it without asking", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(within(itemWith(region(QUESTIONS), "stainless steel")).getByRole("button", { name: /^Dismiss/ }));
    await waitFor(() => expect(within(region(QUESTIONS)).queryByText(/stainless steel/)).not.toBeInTheDocument());
    expect(api.writes()).toEqual([{ method: "POST", path: "/api/knowledge/questions/5/dismiss", tenantId: "7", body: undefined }]);
  });

  it("edits a note in place and keeps the edit when saving fails", async () => {
    mockKnowledge();
    server.use(
      http.put("/api/knowledge/notes/:id", () =>
        HttpResponse.json({ detail: "Couldn't save the change: try again." }, { status: 503 }),
      ),
    );
    const { user } = await renderKnowledge();
    const note = itemWith(region("Notes"), "The showroom is closed on Fridays.");

    await user.click(within(note).getByRole("button", { name: /^Edit/ }));
    const box = within(region("Notes")).getByRole("textbox", { name: "Note" });
    expect(box).toHaveValue("The showroom is closed on Fridays.");
    await user.clear(box);
    await user.type(box, "The showroom is closed on Fridays and Saturdays.");
    await user.click(within(region("Notes")).getByRole("button", { name: "Save note" }));

    expect(await within(region("Notes")).findByText("Couldn't save the change: try again.")).toBeInTheDocument();
    expect(box).toHaveValue("The showroom is closed on Fridays and Saturdays.");
  });

  it("removing a note asks first", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(within(itemWith(region("Notes"), "closed on Fridays")).getByRole("button", { name: /^Remove/ }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove this note?" });
    expect(within(dialog).getByText("Sarah stops answering from it.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(within(region("Notes")).queryByText(/closed on Fridays/)).not.toBeInTheDocument());
    expect(api.writes()).toEqual([{ method: "DELETE", path: "/api/knowledge/notes/3", tenantId: "7", body: undefined }]);
    await waitFor(() => expect(within(region("Notes")).getByRole("button", { name: "Add a note" })).toHaveFocus());
  });

  it("after removing a note with the add form open, focus goes to the form's box", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();

    await user.click(within(region("Notes")).getByRole("button", { name: "Add a note" }));
    await user.click(within(itemWith(region("Notes"), "closed on Fridays")).getByRole("button", { name: /^Remove/ }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(within(region("Notes")).queryByText(/closed on Fridays/)).not.toBeInTheDocument());
    await waitFor(() => expect(within(region("Notes")).getByRole("textbox", { name: "Note" })).toHaveFocus());
  });

  it("asking Keevah shows the answer and its source", async () => {
    const api = mockKnowledge();
    const { user } = await renderKnowledge();
    const ask = region("Ask Keevah");

    await user.type(within(ask).getByLabelText("Question"), "Does the X-200 come in stainless steel?");
    await user.click(within(ask).getByRole("button", { name: "Ask" }));

    const answer = await within(ask).findByText("Yes: the X-200 comes in stainless steel and brushed aluminium.");
    expect(answer.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
    expect(within(ask).getByText("From X-Series catalogue 2026.pdf, page 14 · answered in 1.4 s")).toBeInTheDocument();
    await user.click(within(ask).getByText("Show the passage it came from"));
    expect(within(ask).getByText("The X-200 comes in stainless steel.")).toBeVisible();
    expect(api.writes()).toEqual([
      { method: "POST", path: "/api/knowledge/ask", tenantId: "7", body: { question: "Does the X-200 come in stainless steel?" } },
    ]);
  });

  it("lists every source of an answer, and a note as a note", async () => {
    mockKnowledge();
    server.use(
      http.post("/api/knowledge/ask", () =>
        HttpResponse.json<AskAnswer>({
          answer: "The showroom is closed on Fridays.",
          sources: [
            { title: "Note", locator: "note", kind: "note", text: "The showroom is closed on Fridays." },
            { title: "acme.ae/products", locator: "https://acme.ae/products/showroom", kind: "link", text: "Showroom: open Saturday to Thursday." },
          ],
          found: true,
          ms: 820,
        }),
      ),
    );
    const { user } = await renderKnowledge();
    const ask = region("Ask Keevah");
    await user.type(within(ask).getByLabelText("Question"), "Are you open on Friday?");
    await user.click(within(ask).getByRole("button", { name: "Ask" }));

    expect(await within(ask).findByText("From a note")).toBeInTheDocument();
    expect(within(ask).getByText("From acme.ae/products/showroom")).toBeInTheDocument();
    expect(within(ask).getByText("Answered in 0.8 s")).toBeInTheDocument();
    await user.click(within(ask).getByText("Show the 2 passages it came from"));
    const passages = within(ask).getAllByRole("listitem").filter((li) => li.closest("details"));
    expect(passages.map((li) => li.textContent)).toEqual([
      "A noteThe showroom is closed on Fridays.",
      "Acme.ae/products/showroomShowroom: open Saturday to Thursday.",
    ]);
  });

  it("a name ending in s takes only an apostrophe", async () => {
    mockKnowledge(sample(), { tenant: makeTenant({ name: "Bluebay Clinics", receptionist_name: "Sarah" }) });
    server.use(
      http.post("/api/knowledge/ask", () => HttpResponse.json<AskAnswer>({ answer: "x", sources: [], found: false, ms: 300 })),
    );
    const { user } = await renderKnowledge();
    expect(within(await howItAnswers(user)).getByText(/answers only from Bluebay Clinics' own documents/)).toBeInTheDocument();
    const ask = region("Ask Keevah");
    await user.type(within(ask).getByLabelText("Question"), "Do you sell boats?");
    await user.click(within(ask).getByRole("button", { name: "Ask" }));
    expect(await within(ask).findByText(/^I couldn't find that in Bluebay Clinics' knowledge\./)).toBeInTheDocument();
  });

  it("says when Keevah finds nothing, and when the limit is reached", async () => {
    mockKnowledge();
    let limited = false;
    server.use(
      http.post("/api/knowledge/ask", () =>
        limited
          ? HttpResponse.json({ detail: "Rate limit exceeded: 10 per 1 minute" }, { status: 429 })
          : HttpResponse.json<AskAnswer>({ answer: "I couldn't find that in this organisation's knowledge.", sources: [], found: false, ms: 300 }),
      ),
    );
    const { user } = await renderKnowledge();
    const ask = region("Ask Keevah");
    const field = within(ask).getByLabelText("Question");

    await user.type(field, "Do you sell boats?");
    await user.click(within(ask).getByRole("button", { name: "Ask" }));
    expect(
      await within(ask).findByText("I couldn't find that in Acme Corp's knowledge. A caller asking this would be told they can press 0 for a colleague."),
    ).toBeInTheDocument();

    limited = true;
    await user.click(within(ask).getByRole("button", { name: "Ask" }));
    expect(await within(ask).findByText("That's 10 questions this minute: try again shortly.")).toBeInTheDocument();
    expect(field).toHaveAccessibleDescription(/10 questions this minute/);
  });

  it("a viewer never sees Knowledge in the settings menu", async () => {
    const api = mockKnowledge();
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: makeMe("viewer"), path: "/settings/knowledge" });

    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Knowledge" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Knowledge" })).not.toBeInTheDocument();
    expect(api.calls).toEqual([]);
  });

  it("a super admin's calls carry tenant_id", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = mockKnowledge(sample(), { tenant: makeTenant({ id: 9, name: "Globex", receptionist_name: "Omar" }) });
    const { user } = await renderKnowledge({ me: makeMe("super_admin"), path: "/settings/knowledge?tenant_id=9" });
    expect(screen.getByText(/^What Omar knows about Globex and answers callers from/)).toBeInTheDocument();

    await user.upload(
      within(region("Documents")).getByLabelText("Upload a document"),
      testFile(["%PDF"], "Menu.pdf", "application/pdf"),
    );
    await user.type(within(region("URL links")).getByLabelText("Web address"), "https://globex.example/faq");
    await user.click(within(region("URL links")).getByRole("button", { name: "Add a URL link" }));
    await user.type(within(region("Ask Keevah")).getByLabelText("Question"), "Do you deliver?");
    await user.click(within(region("Ask Keevah")).getByRole("button", { name: "Ask" }));
    await user.click(within(itemWith(region(QUESTIONS), "stainless steel")).getByRole("button", { name: /^Dismiss/ }));
    await waitFor(() => expect(api.writes()).toHaveLength(4));
    await act(() => vi.advanceTimersByTimeAsync(3_000)); // a poll while the new sources are read

    expect(api.calls.filter((c) => c.method === "GET").length).toBeGreaterThan(1);
    expect(api.calls.map((c) => c.path)).toEqual(
      expect.arrayContaining(["/api/knowledge", "/api/knowledge/documents", "/api/knowledge/links", "/api/knowledge/ask", "/api/knowledge/questions/5/dismiss"]),
    );
    expect(api.calls.filter((c) => c.tenantId !== "9")).toEqual([]);
  });

  it("opens a super admin's first organisation when none is chosen", async () => {
    mockKnowledge(sample(), { tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { router } = renderRoutes(routes, { me: makeMe("super_admin"), path: "/settings/knowledge" });
    await waitFor(() => expect(router.state.location.search).toBe("?tenant_id=9"));
    expect(router.state.location.pathname).toBe("/settings/knowledge");
  });
});

describe("KnowledgePage with the app's query client", () => {
  /** As main.tsx renders it: the real createQueryClient(), whose MutationCache toasts unhandled errors. */
  function renderWithAppClient() {
    const queryClient = createQueryClient();
    queryClient.setQueryData(ME_KEY, makeMe("admin"));
    const router = createMemoryRouter(routes, { initialEntries: ["/settings/knowledge"] });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <TooltipProvider>
            <ConfirmProvider>
              <RouterProvider router={router} />
              <Toaster />
            </ConfirmProvider>
          </TooltipProvider>
        </AuthProvider>
      </QueryClientProvider>,
    );
    return userEvent.setup({ applyAccept: false });
  }
  const toasts = () => document.querySelectorAll("[data-sonner-toast]");
  /** Long enough for a toast the MutationCache raised to have rendered. */
  const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 50)));

  it("shows a refused upload and a rate-limited question only where they happened, never as a toast", async () => {
    mockKnowledge();
    server.use(
      http.post("/api/knowledge/documents", () =>
        HttpResponse.json({ detail: "Upload a PDF or Word (.docx) file." }, { status: 415 }),
      ),
      http.post("/api/knowledge/ask", () =>
        HttpResponse.json({ detail: "Rate limit exceeded: 10 per 1 minute" }, { status: 429 }),
      ),
    );
    const user = renderWithAppClient();
    await screen.findByRole("region", { name: "Documents" });

    await user.upload(within(region("Documents")).getByLabelText("Upload a document"), testFile(["hi"], "notes.txt", "text/plain"));
    expect(await within(region("Documents")).findByText("Upload a PDF or Word (.docx) file.")).toBeInTheDocument();

    await user.type(within(region("Ask Keevah")).getByLabelText("Question"), "Do you sell boats?");
    await user.click(within(region("Ask Keevah")).getByRole("button", { name: "Ask" }));
    expect(await within(region("Ask Keevah")).findByText("That's 10 questions this minute: try again shortly.")).toBeInTheDocument();

    await settle();
    expect(toasts()).toHaveLength(0);
    expect(screen.getAllByText("Upload a PDF or Word (.docx) file.")).toHaveLength(1);
    expect(screen.queryByText("Rate limit exceeded: 10 per 1 minute")).not.toBeInTheDocument();
  });
});

describe("pollInterval", () => {
  it("asks every 3 seconds while anything is being read, otherwise every minute", () => {
    const base = sample();
    expect(pollInterval(undefined)).toBe(60_000);
    expect(pollInterval(base)).toBe(60_000);
    expect(pollInterval({ ...base, sources: [makeSource({ status: "reading" })] })).toBe(3_000);
    expect(pollInterval({ ...base, sources: [{ ...LINK, is_reading: true }] })).toBe(3_000);
  });
});

const HOURS = { mon: [["09:00", "17:00"]] };

describe("where an unanswered sales question goes", () => {
  const cases: { name: string; tenant: Partial<Tenant>; ask: string; how: string }[] = [
    {
      name: "a Sales department",
      tenant: { department_extensions: { billing: "1", Sales: "2" }, opening_hours: HOURS },
      ask: "A caller asking this would be offered Sales.",
      how: "A sales question it can't answer goes to Sales, or becomes a message outside opening hours.",
    },
    {
      name: "a sales department of another name",
      tenant: { department_extensions: { "Sales & Marketing": "2" }, opening_hours: HOURS },
      ask: "A caller asking this would be offered Sales & Marketing.",
      how: "A sales question it can't answer goes to Sales & Marketing, or becomes a message outside opening hours.",
    },
    {
      name: "only a fallback extension",
      tenant: { department_extensions: { billing: "1" }, ai_fallback_extension: "100", opening_hours: HOURS },
      ask: "A caller asking this would be told they can press 0 for a colleague.",
      how: "A sales question it can't answer is offered a colleague (press 0), or a message outside opening hours.",
    },
    {
      name: "neither",
      tenant: { department_extensions: {}, ai_fallback_extension: "", opening_hours: HOURS },
      ask: "A caller asking this would be offered to leave a message.",
      how: "A sales question it can't answer becomes a message.",
    },
    {
      name: "a Sales department and no opening hours",
      tenant: { department_extensions: { Sales: "2" }, opening_hours: {} },
      ask: "A caller asking this would be offered Sales.",
      how: "A sales question it can't answer goes to Sales.",
    },
  ];

  it.each(cases)("with $name", async ({ tenant, ask, how }) => {
    mockKnowledge(sample(), { tenant: makeTenant({ receptionist_name: "Sarah", ...tenant }) });
    const { user } = await renderKnowledge();
    expect(within(await howItAnswers(user)).getByText(how)).toBeInTheDocument();

    server.use(
      http.post("/api/knowledge/ask", () =>
        HttpResponse.json<AskAnswer>({ answer: "x", sources: [], found: false, ms: 300 }),
      ),
    );
    await user.type(within(region("Ask Keevah")).getByLabelText("Question"), "Do you sell boats?");
    await user.click(within(region("Ask Keevah")).getByRole("button", { name: "Ask" }));
    expect(
      await within(region("Ask Keevah")).findByText(`I couldn't find that in Acme Corp's knowledge. ${ask}`),
    ).toBeInTheDocument();
  });
});

describe("a note that could not be taken in", () => {
  const FAILED = { status: "failed" as const, status_detail: "Couldn't index this source" };

  it("is not announced as simply saved when added", async () => {
    mockKnowledge();
    server.use(
      http.post("/api/knowledge/notes", () => HttpResponse.json(makeNote({ id: 50, text: "Open late.", ...FAILED }), { status: 201 })),
    );
    const { user } = await renderKnowledge();
    await user.click(within(region("Notes")).getByRole("button", { name: "Add a note" }));
    await user.type(within(region("Notes")).getByRole("textbox", { name: "Note" }), "Open late.");
    await user.click(within(region("Notes")).getByRole("button", { name: "Save note" }));

    expect(
      await within(region("Notes")).findByText("Note saved, but Sarah can't use it yet. Save it again to retry."),
    ).toBeInTheDocument();
  });

  it("is announced the same way when edited, and its row says what to do", async () => {
    const initial = sample();
    initial.notes = [makeNote({ ...FAILED })];
    mockKnowledge(initial);
    server.use(
      http.put("/api/knowledge/notes/:id", () => HttpResponse.json(makeNote({ text: "Closed Fridays.", ...FAILED }))),
    );
    const { user } = await renderKnowledge();
    const row = itemWith(region("Notes"), "The showroom is closed on Fridays.");
    expect(within(row).getByText("Couldn't read")).toBeInTheDocument();
    expect(within(row).getByText("Not in use yet · save it again to retry")).toBeInTheDocument();
    expect(within(row).queryByText("Couldn't index this source")).not.toBeInTheDocument();

    await user.click(within(row).getByRole("button", { name: /^Edit/ }));
    await user.click(within(region("Notes")).getByRole("button", { name: "Save note" }));
    expect(
      await within(region("Notes")).findByText("Note saved, but Sarah can't use it yet. Save it again to retry."),
    ).toBeInTheDocument();
  });

  it("a note that is ready is announced Note saved.", async () => {
    mockKnowledge();
    const { user } = await renderKnowledge();
    await user.click(within(region("Notes")).getByRole("button", { name: "Add a note" }));
    await user.type(within(region("Notes")).getByRole("textbox", { name: "Note" }), "Open late.");
    await user.click(within(region("Notes")).getByRole("button", { name: "Save note" }));
    expect(await within(region("Notes")).findByText("Note saved.")).toBeInTheDocument();
  });

  it("a failed document still shows the API's detail", async () => {
    const initial = sample();
    initial.sources = [makeSource({ status: "failed", status_detail: "Couldn't read this PDF" })];
    mockKnowledge(initial);
    await renderKnowledge();
    expect(within(region("Documents")).getByText("Couldn't read this PDF")).toBeInTheDocument();
  });
});
