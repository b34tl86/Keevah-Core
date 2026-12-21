import { setWidth, resetWidth } from "@/test/width";
import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { describe, expect, it } from "vitest";
import { withCaps } from "@/test/caps";
import { routes as appRoutes } from "@/router";
import { fieldError, server } from "@/test/msw";
import { makeMe, makeTenant, renderPage, renderRoutes } from "@/test/render";
import type { CallerSettings, Contact, ContactInput, Me } from "@/types/api";
import { ContactsPage } from "./ContactsPage";

afterEach(() => {
  toast.dismiss();
});

function makeContact(overrides: Partial<Contact> = {}): Contact {
  return {
    id: 1,
    name: "Ahmed at Emaar",
    number: "+971501234567",
    created_at: "2026-11-01T09:00:00",
    created_by: "John Smith",
    last_dialled_at: "2026-11-05T10:00:00",
    last_dialled_by: "John Smith",
    times_dialled: 3,
    source: "dial_out",
    last_called_at: null,
    times_called: 0,
    suggested_name: null,
    other_numbers: [],
    kept: false,
    company: null,
    email: null,
    job_title: null,
    notes: null,
    say_as: null,
    suggested_say_as: null,
    ...overrides,
  };
}

const CONTACTS: Contact[] = [
  makeContact(),
  makeContact({
    id: 2,
    name: "Dubai Municipality",
    number: "+97142345678",
    created_by: "Ada Admin",
    last_dialled_at: null,
    last_dialled_by: null,
    times_dialled: 0,
    source: "admin",
  }),
];

const SARA = makeContact({
  id: 3,
  name: "Sara Khan",
  number: "+971559876543",
  created_by: null,
  last_dialled_at: null,
  last_dialled_by: null,
  times_dialled: 0,
  source: "call",
  last_called_at: "2026-11-10T08:00:00",
  times_called: 4,
  suggested_name: "Sara K",
});

const CALLER_SETTINGS: CallerSettings = {
  recognise_callers: true,
  recognise_days: 30,
  save_caller_contacts: true,
  country_code: "971",
};

/** The contacts API for organisation `tenantId`; bodies sent are recorded. */
function mockContacts({
  contacts = CONTACTS,
  tenantId = 7,
  create,
  update,
}: {
  contacts?: Contact[];
  tenantId?: number;
  create?: (body: ContactInput) => Response;
  update?: (body: ContactInput) => Response;
} = {}) {
  let list = [...contacts];
  const sent = {
    created: [] as ContactInput[],
    updated: [] as Array<[string, ContactInput]>,
    deleted: [] as string[],
    suggestions: [] as Array<[string, boolean]>,
    merged: [] as Array<[string, number]>,
    kept: [] as Array<{ ids: number[]; kept: boolean }>,
    imported: [] as string[],
    settings: [] as CallerSettings[],
  };
  const base = `/api/tenants/${tenantId}/contacts`;
  server.use(
    http.get(base, () => HttpResponse.json(list)),
    http.get(`/api/tenants/${tenantId}/caller-settings`, () => HttpResponse.json(CALLER_SETTINGS)),
    http.put(`/api/tenants/${tenantId}/caller-settings`, async ({ request }) => {
      const body = (await request.json()) as CallerSettings;
      sent.settings.push(body);
      return HttpResponse.json(body);
    }),
    http.post(`${base}/:id/suggestion`, async ({ request, params }) => {
      const { accept } = (await request.json()) as { accept: boolean };
      sent.suggestions.push([String(params.id), accept]);
      list = list.map((c) =>
        String(c.id) === params.id ? { ...c, name: accept ? (c.suggested_name ?? c.name) : c.name, suggested_name: null } : c,
      );
      return HttpResponse.json(list.find((c) => String(c.id) === params.id));
    }),
    http.post(`${base}/:id/merge`, async ({ request, params }) => {
      const { other_id } = (await request.json()) as { other_id: number };
      sent.merged.push([String(params.id), other_id]);
      const other = list.find((c) => c.id === other_id);
      list = list
        .filter((c) => c.id !== other_id)
        .map((c) => (String(c.id) === params.id ? { ...c, other_numbers: other ? [{ number: other.number, label: "other" as const }] : [] } : c));
      return HttpResponse.json(list.find((c) => String(c.id) === params.id));
    }),
    http.post(`${base}/keep`, async ({ request }) => {
      const body = (await request.json()) as { ids: number[]; kept: boolean };
      sent.kept.push(body);
      list = list.map((c) => (body.ids.includes(c.id) ? { ...c, kept: body.kept } : c));
      return HttpResponse.json({ updated: body.ids.length });
    }),
    http.post(`${base}/import`, async ({ request }) => {
      const form = await request.formData();
      sent.imported.push((form.get("file") as File).name);
      return HttpResponse.json({
        added: 2,
        updated: 1,
        problems: [{ row: 3, field: "number", message: "050 12 is not a UAE number." }],
      });
    }),
    http.post(base, async ({ request }) => {
      const body = (await request.json()) as ContactInput;
      sent.created.push(body);
      if (create) return create(body);
      const added = makeContact({ id: 99, name: body.name, number: "+971509998888", last_dialled_at: null, times_dialled: 0 });
      list = [...list, added];
      return HttpResponse.json(added, { status: 201 });
    }),
    http.put(`${base}/:id`, async ({ request, params }) => {
      const body = (await request.json()) as ContactInput;
      sent.updated.push([String(params.id), body]);
      if (update) return update(body);
      list = list.map((c) => (String(c.id) === params.id ? { ...c, name: body.name } : c));
      return HttpResponse.json(list.find((c) => String(c.id) === params.id));
    }),
    http.delete(`${base}/:id`, ({ params }) => {
      sent.deleted.push(String(params.id));
      list = list.filter((c) => String(c.id) !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("/api/tenants/:id", ({ params }) => HttpResponse.json(makeTenant({ id: Number(params.id), name: "Globex" }))),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 9, name: "Globex" })])),
  );
  return sent;
}

async function renderContacts({ me = makeMe("admin"), path = "/settings/contacts" }: { me?: Me; path?: string } = {}) {
  const utils = renderPage(<ContactsPage />, { path, me });
  await screen.findByRole("table", { name: "Contacts" });
  return utils;
}

describe("ContactsPage: the list", () => {
  it("shows each contact's name, UAE number, when it was last dialled and by whom, and how often", async () => {
    mockContacts();
    await renderContacts();

    expect(screen.getByRole("heading", { level: 1, name: "Contacts" })).toBeInTheDocument();
    const ahmed = screen.getByRole("row", { name: /Ahmed at Emaar/ });
    expect(within(ahmed).getByText("050 123 4567")).toBeInTheDocument();
    expect(within(ahmed).getByText("by John Smith")).toBeInTheDocument();
    expect(within(ahmed).getByText("3")).toBeInTheDocument();
    const dubai = screen.getByRole("row", { name: /Dubai Municipality/ });
    expect(within(dubai).getByText("04 234 5678")).toBeInTheDocument();
    expect(within(dubai).getByText("Never")).toBeInTheDocument();
    expect(within(dubai).getByText("Not dialled yet")).toBeInTheDocument();
  });

  it("says when there are none yet, and offers to add one", async () => {
    mockContacts({ contacts: [] });
    renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    expect(await screen.findByText("No contacts yet")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Add contact" }).length).toBeGreaterThan(0);
  });

  it("finds a contact by name, or by number however it's typed", async () => {
    mockContacts();
    const { user } = await renderContacts();
    const search = screen.getByRole("searchbox", { name: "Search contacts" });

    await user.type(search, "emaar");
    expect(screen.getByRole("row", { name: /Ahmed at Emaar/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Dubai Municipality/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 2 contacts")).toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "042345678");
    expect(screen.getByRole("row", { name: /Dubai Municipality/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "nobody");
    expect(screen.getByText("No contacts match")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getAllByRole("row")).toHaveLength(3); // the header and two contacts
  });

  it("looks at the organisation a super admin picked", async () => {
    mockContacts({ tenantId: 9 });
    await renderContacts({ me: makeMe("super_admin"), path: "/settings/contacts?tenant_id=9" });
    expect(screen.getByRole("row", { name: /Ahmed at Emaar/ })).toBeInTheDocument();
    expect(await screen.findByText(/People and numbers Globex knows/)).toBeInTheDocument();
  });
});

describe("ContactsPage: add, edit and delete", () => {
  it("checks the fields before sending, then adds the contact", async () => {
    const sent = mockContacts();
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Add contact" }));
    const dialog = await screen.findByRole("dialog", { name: "Add contact" });
    await user.click(within(dialog).getByRole("button", { name: "Add contact" }));
    expect(await within(dialog).findByText("Enter a name.")).toBeInTheDocument();
    expect(within(dialog).getByText("Enter a UAE mobile or landline number, like 050 123 4567.")).toBeInTheDocument();
    expect(sent.created).toEqual([]);

    await user.type(within(dialog).getByLabelText("Name"), "Emirates NBD");
    await user.type(within(dialog).getByLabelText("Number"), "050 999 8888");
    await user.click(within(dialog).getByRole("button", { name: "Add contact" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.created).toEqual([
      {
        name: "Emirates NBD",
        number: "050 999 8888",
        say_as: null,
        company: null,
        job_title: null,
        email: null,
        other_numbers: [],
        notes: null,
        kept: true,
      },
    ]);
    expect(await screen.findByText("Emirates NBD added")).toBeInTheDocument();
    expect(await screen.findByRole("row", { name: /Emirates NBD/ })).toBeInTheDocument();
  });

  it("puts the server's reason under the field it's about", async () => {
    mockContacts({
      create: () => fieldError("number", "+971 50 123 4567 is already saved as Ahmed at Emaar.", 422),
    });
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Add contact" }));
    const dialog = await screen.findByRole("dialog", { name: "Add contact" });
    await user.type(within(dialog).getByLabelText("Name"), "Ahmed again");
    await user.type(within(dialog).getByLabelText("Number"), "0501234567");
    await user.click(within(dialog).getByRole("button", { name: "Add contact" }));

    const number = within(dialog).getByLabelText("Number");
    await waitFor(() => expect(number).toHaveAccessibleDescription(/is already saved as Ahmed at Emaar\./));
    expect(number).toHaveAttribute("aria-invalid", "true");
    expect(number).toHaveFocus();
    expect(screen.getByRole("dialog", { name: "Add contact" })).toBeInTheDocument();
  });

  it("says so at the limit", async () => {
    mockContacts({ create: () => HttpResponse.json({ detail: "Up to 1,000 contacts." }, { status: 409 }) });
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Add contact" }));
    const dialog = await screen.findByRole("dialog", { name: "Add contact" });
    await user.type(within(dialog).getByLabelText("Name"), "One more");
    await user.type(within(dialog).getByLabelText("Number"), "0501112222");
    await user.click(within(dialog).getByRole("button", { name: "Add contact" }));
    expect(await within(dialog).findByText("Up to 1,000 contacts.")).toBeInTheDocument();
  });

  it("edits a contact, starting from its number as it's dialled in the UAE", async () => {
    const sent = mockContacts();
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Actions for Ahmed at Emaar" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Ahmed at Emaar" });
    expect(within(dialog).getByLabelText("Number")).toHaveValue("050 123 4567");

    const name = within(dialog).getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Ahmed (Emaar)");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.updated).toEqual([
      [
        "1",
        {
          name: "Ahmed (Emaar)",
          number: "050 123 4567",
          say_as: null,
          company: null,
          job_title: null,
          email: null,
          other_numbers: [],
          notes: null,
          kept: false,
        },
      ],
    ]);
    expect(await screen.findByRole("row", { name: /Ahmed \(Emaar\)/ })).toBeInTheDocument();
  });

  it("asks before deleting, and deletes only when confirmed", async () => {
    const sent = mockContacts();
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Actions for Ahmed at Emaar" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    let confirm = await screen.findByRole("alertdialog", { name: "Delete Ahmed at Emaar?" });
    await user.click(within(confirm).getByRole("button", { name: "Cancel" }));
    expect(sent.deleted).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Actions for Ahmed at Emaar" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    confirm = await screen.findByRole("alertdialog", { name: "Delete Ahmed at Emaar?" });
    await user.click(within(confirm).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument());
    expect(sent.deleted).toEqual(["1"]);
    expect(await screen.findByText("Ahmed at Emaar deleted")).toBeInTheDocument();
  });
});

describe("ContactsPage: callers", () => {
  it("filters by where a contact came from, and shows a caller's calls", async () => {
    mockContacts({ contacts: [...CONTACTS, SARA] });
    const { user } = await renderContacts();

    const sara = screen.getByRole("row", { name: /Sara Khan/ });
    expect(within(sara).getByText("From a call")).toBeInTheDocument();
    expect(within(sara).getByRole("link", { name: "See calls from Sara Khan" })).toHaveAttribute(
      "href",
      "/call-logs?caller_id=559876543",
    );

    await user.click(screen.getByRole("combobox", { name: "Filter by where they came from" }));
    await user.click(await screen.findByRole("option", { name: "From a call" }));
    expect(screen.getByRole("row", { name: /Sara Khan/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 3 contacts")).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: "Filter by where they came from" }));
    await user.click(await screen.findByRole("option", { name: "Added by an admin" }));
    expect(screen.getByRole("row", { name: /Dubai Municipality/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Sara Khan/ })).not.toBeInTheDocument();
  });

  it("uses or dismisses a name a later caller gave, never by itself", async () => {
    const sent = mockContacts({ contacts: [SARA] });
    const { user } = await renderContacts();

    expect(screen.getByText(/A caller gave the name/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Rename Sara Khan to Sara K" }));
    expect(await screen.findByText("Renamed to Sara K")).toBeInTheDocument();
    expect(sent.suggestions).toEqual([["3", true]]);
    await waitFor(() => expect(screen.queryByText(/A caller gave the name/)).not.toBeInTheDocument());
  });

  it("merges two contacts for the same person", async () => {
    const sent = mockContacts({ contacts: [...CONTACTS, SARA] });
    const { user } = await renderContacts();

    await user.click(screen.getByRole("button", { name: "Actions for Sara Khan" }));
    await user.click(await screen.findByRole("menuitem", { name: "Merge…" }));
    const dialog = await screen.findByRole("dialog", { name: "Merge into Sara Khan" });
    await user.click(within(dialog).getByRole("button", { name: "Merge" }));
    expect(within(dialog).getByText("Choose the contact to merge.")).toBeInTheDocument();

    await user.selectOptions(within(dialog).getByLabelText("Contact to merge"), "Ahmed at Emaar · 050 123 4567");
    await user.click(within(dialog).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.merged).toEqual([["3", 1]]);
    expect(await screen.findByText("Ahmed at Emaar merged into Sara Khan")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument());
    expect(within(screen.getByRole("row", { name: /Sara Khan/ })).getByText("+1 other")).toBeInTheDocument();
  });

  it("saves the returning caller settings", async () => {
    const sent = mockContacts();
    const { user } = await renderContacts();

    const card = screen.getByRole("region", { name: "Returning callers" });
    const save = await within(card).findByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await user.click(within(card).getByRole("checkbox", { name: "Save callers as contacts" }));
    await user.selectOptions(within(card).getByLabelText("Look back in calls for"), "90 days");
    const code = within(card).getByLabelText("Country code for local numbers");
    await user.clear(code);
    await user.type(code, "+44");
    await user.click(save);

    expect(await screen.findByText("Returning caller settings saved")).toBeInTheDocument();
    expect(sent.settings).toEqual([
      { recognise_callers: true, recognise_days: 90, save_caller_contacts: false, country_code: "44" },
    ]);
  });

  it("hides the look-back period while recognition is off", async () => {
    mockContacts();
    const { user } = await renderContacts();
    const card = screen.getByRole("region", { name: "Returning callers" });
    await user.click(await within(card).findByRole("checkbox", { name: "Recognise returning callers" }));
    expect(within(card).queryByLabelText("Look back in calls for")).not.toBeInTheDocument();
  });
});

describe("ContactsPage: what each permission allows", () => {
  const viewer = () => withCaps(makeMe("staff"), { add: ["contacts.view"] });
  const openMenu = async (user: Awaited<ReturnType<typeof renderContacts>>["user"], name: string) => {
    await user.click(screen.getByRole("button", { name: `Actions for ${name}` }));
    return screen.findAllByRole("menuitem");
  };

  it("lets someone with only View contacts look, and nothing more", async () => {
    mockContacts({ contacts: [...CONTACTS, SARA] });
    const { user } = await renderContacts({ me: viewer() });
    expect(screen.queryByRole("button", { name: "Add contact" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Rename Sara Khan/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Keep the name/ })).not.toBeInTheDocument();
    const items = (await openMenu(user, "Ahmed at Emaar")).map((i) => i.textContent);
    expect(items).toEqual(["See their calls"]);
    expect(screen.queryByText("Returning callers")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Dialling out" })).not.toBeInTheDocument();
  });

  it("lets Add and edit add, edit and answer suggestions, but not merge or delete", async () => {
    mockContacts({ contacts: [...CONTACTS, SARA] });
    const { user } = await renderContacts({ me: withCaps(viewer(), { add: ["contacts.edit"] }) });
    expect(screen.getByRole("button", { name: "Add contact" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rename Sara Khan to Sara K" })).toBeInTheDocument();
    const items = (await openMenu(user, "Ahmed at Emaar")).map((i) => i.textContent);
    expect(items).toEqual(["Edit", "See their calls"]);
  });

  it("lets Merge and delete merge and delete", async () => {
    mockContacts();
    const { user } = await renderContacts({ me: withCaps(viewer(), { add: ["contacts.delete"] }) });
    const items = (await openMenu(user, "Ahmed at Emaar")).map((i) => i.textContent);
    expect(items).toEqual(["Merge…", "See their calls", "Delete"]);
  });

  it("shows the caller settings card only with dial_out.manage", async () => {
    mockContacts();
    await renderContacts({ me: viewer() });
    expect(screen.queryByRole("heading", { name: "Returning callers" })).not.toBeInTheDocument();
  });

  it("opens the Contacts route, with Contacts in the Settings menu, for a contacts-only member", async () => {
    mockContacts();
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])), http.get("/api/tenants/:id", () => HttpResponse.json(makeTenant())));
    renderRoutes(appRoutes, { me: viewer(), path: "/settings/contacts" });
    expect(await screen.findByRole("table", { name: "Contacts" })).toBeInTheDocument();
    const menu = screen.getByRole("navigation", { name: "Settings" });
    expect(within(menu).getByRole("link", { name: "Contacts", hidden: true })).toBeInTheDocument();
    expect(within(menu).queryByRole("link", { name: "Dialling out", hidden: true })).not.toBeInTheDocument();
  });

  it("keeps the route closed to someone without View contacts, even with dial_out.manage", async () => {
    mockContacts();
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: withCaps(makeMe("staff"), { add: ["dial_out.manage"] }), path: "/settings/contacts" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });
});

describe("ContactsPage: on phones (#56)", () => {
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  async function renderRows(contacts: Contact[] = [...CONTACTS, SARA], me: Me = makeMe("admin")) {
    mockContacts({ contacts });
    const utils = renderPage(<ContactsPage />, { path: "/settings/contacts", me });
    await screen.findByText("Sara Khan");
    return utils;
  }

  it("lists contacts as rows, not a table", async () => {
    await renderRows();
    expect(screen.queryByRole("table")).toBeNull();
    const row = within(screen.getByText("Sara Khan").closest("li")!);
    expect(row.getByText(/055 987 6543/)).toBeInTheDocument();
    expect(row.getByText(/From a call/)).toBeInTheDocument();
    expect(row.getByText(/Called 4 times, last on/)).toBeInTheDocument();
  });

  it("the menu lists Edit, Merge…, See their calls and Delete", async () => {
    const { user } = await renderRows();
    await user.click(screen.getByRole("button", { name: "Actions for Sara Khan" }));
    const items = (await screen.findAllByRole("menuitem")).map((i) => i.textContent);
    expect(items).toEqual(["Edit", "Merge…", "See their calls", "Delete"]);
    expect(screen.getByRole("menuitem", { name: "See their calls" })).toHaveAttribute("href", "/call-logs?caller_id=559876543");
  });

  it("a viewer's menu has only See their calls, and no suggestion buttons", async () => {
    const viewer = withCaps(makeMe("staff"), { add: ["contacts.view"] });
    const { user } = await renderRows([...CONTACTS, SARA], viewer);
    expect(screen.queryByRole("button", { name: /Rename Sara Khan/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Actions for Sara Khan" }));
    expect((await screen.findAllByRole("menuitem")).map((i) => i.textContent)).toEqual(["See their calls"]);
  });

  it("Use it sends the answer", async () => {
    const sent = mockContacts({ contacts: [SARA] });
    const { user } = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Rename Sara Khan to Sara K" }));
    await waitFor(() => expect(sent.suggestions).toEqual([["3", true]]));
  });

  it("choosing From a call in the Filter sheet shows a chip, and removing it shows every contact again", async () => {
    const { user } = await renderRows();
    expect(screen.getByText("Ahmed at Emaar")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Filter" }));
    expect(await screen.findByRole("dialog", { name: "Filter contacts" })).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "Filter by where they came from" }));
    await user.click(await screen.findByRole("option", { name: "From a call" }));
    await user.click(screen.getByRole("button", { name: "Show contacts" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("From:")).toBeInTheDocument();
    expect(screen.queryByText("Ahmed at Emaar")).toBeNull();
    expect(screen.getByText("Sara Khan")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove filter: From" }));
    expect(await screen.findByText("Ahmed at Emaar")).toBeInTheDocument();
    expect(screen.queryByText("From:")).toBeNull();
  });

  it("sorts by Calls", async () => {
    const { user } = await renderRows();
    expect(screen.getByText("Sort by")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Calls/ }));
    await user.click(screen.getByRole("button", { name: /^Calls/ }));
    const first = screen.getAllByRole("listitem")[0]!;
    expect(first.textContent).toContain("Sara Khan");
  });

  it("keeps the table from 768 px up", async () => {
    resetWidth();
    setWidth(1024);
    mockContacts();
    renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    expect(await screen.findByRole("table", { name: "Contacts" })).toBeInTheDocument();
  });
});

describe("ContactsPage: tap targets", () => {
  afterEach(() => resetWidth());

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, Add contact and the find box have min-h-11: %s", async (width, expected) => {
    setWidth(width);
    mockContacts({ contacts: [...CONTACTS, SARA] });
    renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    await screen.findByText("Sara Khan");
    for (const el of [screen.getAllByRole("button", { name: "Add contact" })[0]!, screen.getByRole("searchbox", { name: "Search contacts" })]) {
      expect(el.classList.contains("min-h-11")).toBe(expected);
    }
  });
});

describe("ContactsPage: kept contacts, details and CSV (#68)", () => {
  const KEPT = makeContact({ id: 10, name: "Kept Kim", source: "call", kept: true, last_called_at: "2026-11-10T08:00:00", times_called: 2, last_dialled_at: null, times_dialled: 0 });
  const FADING = makeContact({ id: 11, name: "Fading Fay", number: "+971502223333", source: "call", kept: false, last_called_at: "2026-11-11T08:00:00", times_called: 1, last_dialled_at: null, times_dialled: 0 });
  const WEBER = makeContact({
    id: 12,
    name: "Walter",
    number: "+971504445555",
    company: "Weber GmbH",
    job_title: "Buyer",
    notes: "Prefers mornings",
    other_numbers: [{ number: "+97143334444", label: "office" }],
  });

  it("marks a kept contact with a pin and its explanation", async () => {
    mockContacts({ contacts: [KEPT, FADING] });
    await renderContacts();
    const kept = screen.getByRole("row", { name: /Kept Kim/ });
    expect(within(kept).getByLabelText("Kept: the retention period never removes it")).toBeInTheDocument();
    const fading = screen.getByRole("row", { name: /Fading Fay/ });
    expect(within(fading).queryByLabelText("Kept: the retention period never removes it")).not.toBeInTheDocument();
  });

  it("filters to the contacts that can expire: saved from a call and not kept", async () => {
    mockContacts({ contacts: [...CONTACTS, KEPT, FADING] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("combobox", { name: "Filter by whether they're kept" }));
    await user.click(await screen.findByRole("option", { name: "Can expire" }));
    expect(screen.getByRole("row", { name: /Fading Fay/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Kept Kim/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument();
  });

  it("finds a contact by company", async () => {
    mockContacts({ contacts: [...CONTACTS, WEBER] });
    const { user } = await renderContacts();
    await user.type(screen.getByRole("searchbox", { name: "Search contacts" }), "weber");
    expect(screen.getByRole("row", { name: /Walter/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ahmed at Emaar/ })).not.toBeInTheDocument();
  });

  it("keeps the selected contacts permanently", async () => {
    const sent = mockContacts({ contacts: [KEPT, FADING, WEBER] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("checkbox", { name: "Select Fading Fay" }));
    await user.click(screen.getByRole("checkbox", { name: "Select Walter" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep permanently" }));
    await waitFor(() => expect(sent.kept).toEqual([{ ids: [11, 12], kept: true }]));
    expect(await screen.findByText("Kept 2 contacts")).toBeInTheDocument();
    expect(screen.queryByText("2 selected")).not.toBeInTheDocument();
  });

  it("lets selected contacts expire again", async () => {
    const sent = mockContacts({ contacts: [KEPT, FADING] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("checkbox", { name: "Select Kept Kim" }));
    await user.click(screen.getByRole("button", { name: "Let expire" }));
    await waitFor(() => expect(sent.kept).toEqual([{ ids: [10], kept: false }]));
    expect(await screen.findByText("1 contact can expire again")).toBeInTheDocument();
  });

  it("doesn't claim a hand-added contact can expire", async () => {
    const sent = mockContacts({ contacts: [WEBER, FADING] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("checkbox", { name: "Select Walter" }));
    await user.click(screen.getByRole("button", { name: "Let expire" }));
    await waitFor(() => expect(sent.kept).toEqual([{ ids: [12], kept: false }]));
    expect(await screen.findByText("Updated 1 contact")).toBeInTheDocument();
  });

  it("opens the details with labelled numbers and the staff-only notes", async () => {
    mockContacts({ contacts: [WEBER] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("button", { name: "Walter" }));
    const sheet = await screen.findByRole("dialog", { name: "Walter" });
    expect(await within(sheet).findByText("Office")).toBeInTheDocument();
    expect(within(sheet).getByText("04 333 4444")).toBeInTheDocument();
    expect(within(sheet).getByText("Notes (staff only, never said to callers)")).toBeInTheDocument();
    expect(within(sheet).getByText("Prefers mornings")).toBeInTheDocument();
    expect(within(sheet).getByText("Weber GmbH")).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("says when a contact can expire, and that nothing expires without a retention period", async () => {
    mockContacts({ contacts: [FADING] });
    server.use(http.get("/api/tenants/:id", () => HttpResponse.json(makeTenant({ id: 7, retention_days: 30 }))));
    const first = await renderContacts();
    await first.user.click(screen.getByRole("button", { name: "Fading Fay" }));
    const sheet = await screen.findByRole("dialog", { name: "Fading Fay" });
    expect(await within(sheet).findByText(/^Can expire: removed on /)).toBeInTheDocument();
    first.unmount();

    mockContacts({ contacts: [FADING] });
    server.use(http.get("/api/tenants/:id", () => HttpResponse.json(makeTenant({ id: 7, retention_days: null }))));
    const second = await renderContacts();
    await second.user.click(screen.getByRole("button", { name: "Fading Fay" }));
    const again = await screen.findByRole("dialog", { name: "Fading Fay" });
    expect(await within(again).findByText("Never removed: this organisation keeps callers' contacts")).toBeInTheDocument();
  });

  it("imports a CSV file and lists the rows that didn't work", async () => {
    const sent = mockContacts({ contacts: [WEBER] });
    const { user } = await renderContacts();
    await user.click(screen.getByRole("button", { name: "Import CSV" }));
    const dialog = await screen.findByRole("dialog", { name: "Import contacts" });
    await user.upload(within(dialog).getByLabelText("CSV file"), new File(["name,number\n"], "people.csv", { type: "text/csv" }));
    await user.click(within(dialog).getByRole("button", { name: "Import" }));
    expect(await within(dialog).findByText("Added 2, updated 1")).toBeInTheDocument();
    expect(within(dialog).getByText("Row 3: 050 12 is not a UAE number.")).toBeInTheDocument();
    expect(sent.imported).toHaveLength(1);
  });

  it("offers Export CSV to a viewer, and Import CSV only to an editor", async () => {
    mockContacts({ contacts: [WEBER] });
    await renderContacts();
    expect(screen.getByRole("link", { name: "Export CSV" })).toHaveAttribute("href", expect.stringContaining("/contacts/export"));
    expect(screen.getByRole("button", { name: "Import CSV" })).toBeInTheDocument();
  });

  it("hides Import CSV from someone who can only view", async () => {
    mockContacts({ contacts: [WEBER] });
    await renderContacts({ me: withCaps(makeMe("admin"), { remove: ["contacts.edit", "contacts.delete"] }) });
    expect(screen.getByRole("link", { name: "Export CSV" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Import CSV" })).not.toBeInTheDocument();
  });
});
