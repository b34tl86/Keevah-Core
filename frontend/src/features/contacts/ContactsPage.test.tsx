import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { describe, expect, it } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import type { Contact, ContactInput, Me } from "@/types/api";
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
  }),
];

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
  const sent = { created: [] as ContactInput[], updated: [] as Array<[string, ContactInput]>, deleted: [] as string[] };
  const base = `/api/tenants/${tenantId}/contacts`;
  server.use(
    http.get(base, () => HttpResponse.json(list)),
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

    expect(screen.getByRole("heading", { level: 1, name: "Dial-out contacts" })).toBeInTheDocument();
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
    expect(await screen.findByText(/Outside numbers staff at Globex/)).toBeInTheDocument();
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
    expect(sent.created).toEqual([{ name: "Emirates NBD", number: "050 999 8888" }]);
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
    expect(sent.updated).toEqual([["1", { name: "Ahmed (Emaar)", number: "050 123 4567" }]]);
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
