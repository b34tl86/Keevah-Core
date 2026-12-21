import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { CallerSettings, Contact, ContactInput } from "@/types/api";
import { ContactsPage } from "./ContactsPage";

const BASE = "/api/tenants/7/contacts";
const SETTINGS: CallerSettings = { recognise_callers: true, recognise_days: 30, save_caller_contacts: true, country_code: "971" };

const JOHANN: Contact = {
  id: 1,
  name: "Johann",
  number: "+971501234567",
  created_at: "2026-11-01T09:00:00",
  created_by: null,
  last_dialled_at: null,
  last_dialled_by: null,
  times_dialled: 0,
  source: "admin",
  last_called_at: null,
  times_called: 0,
  suggested_name: null,
  other_numbers: [],
  kept: true,
  company: null,
  email: null,
  job_title: null,
  notes: null,
  say_as: null,
  suggested_say_as: null,
};

function mock(contacts: Contact[], extra?: { put?: () => Response }) {
  const sent = {
    updated: [] as ContactInput[],
    said: [] as unknown[],
    suggestions: [] as unknown[],
    sounds: [] as unknown[],
  };
  server.use(
    http.get(BASE, () => HttpResponse.json(contacts)),
    http.get("/api/tenants/7/caller-settings", () => HttpResponse.json(SETTINGS)),
    http.get("/api/tenants/7/name-sounds", () => HttpResponse.json([])),
    http.post(`${BASE}/say`, async ({ request }) => {
      sent.said.push(await request.json());
      return new HttpResponse(new Uint8Array([1, 2, 3]), { headers: { "Content-Type": "audio/wav" } });
    }),
    http.post(`${BASE}/:id/suggestion`, async ({ request }) => {
      sent.suggestions.push(await request.json());
      return HttpResponse.json({ ...contacts[0], suggested_say_as: null });
    }),
    http.put(`${BASE}/:id`, async ({ request }) => {
      sent.updated.push((await request.json()) as ContactInput);
      return extra?.put?.() ?? HttpResponse.json(contacts[0]);
    }),
  );
  return sent;
}

async function openEdit(name = "Johann") {
  const utils = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
  await screen.findByRole("table", { name: "Contacts" });
  await utils.user.click(screen.getByRole("button", { name: `Actions for ${name}` }));
  await utils.user.click(await screen.findByRole("menuitem", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog", { name: `Edit ${name}` });
  return { ...utils, dialog };
}

describe("the contact dialog's details", () => {
  it("saves an other number with its label", async () => {
    const sent = mock([JOHANN]);
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("button", { name: "Add a number" }));
    await user.type(within(dialog).getByLabelText("Other number 1"), "04 234 5678");
    await user.selectOptions(within(dialog).getByLabelText("Label for other number 1"), "Office");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent.updated).toHaveLength(1));
    expect(sent.updated[0]?.other_numbers).toEqual([{ number: "04 234 5678", label: "office" }]);
    expect(sent.updated[0]).toMatchObject({ name: "Johann", say_as: null, company: null, kept: true });
  });

  it("focuses the other number the server rejected", async () => {
    mock([JOHANN], { put: () => fieldError("other_numbers.0", "That is not a UAE number.", 422) });
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("button", { name: "Add a number" }));
    await user.type(within(dialog).getByLabelText("Other number 1"), "123");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("That is not a UAE number.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Other number 1")).toHaveFocus();
  });

  it("rejects a respelling with digits, in the server's words, and doesn't save", async () => {
    const sent = mock([JOHANN]);
    const { user, dialog } = await openEdit();
    await user.type(within(dialog).getByLabelText("How to say it"), "Yo4nn");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("Use letters only, as it should sound, for example Yohann")).toBeInTheDocument();
    expect(sent.updated).toHaveLength(0);
    expect(within(dialog).getByRole("button", { name: "Play" })).toBeDisabled();
  });

  it.each(["'Yohann", "-Yohann", " 'Yo"])("rejects the respelling %j that the server refuses", async (text) => {
    const sent = mock([JOHANN]);
    const { user, dialog } = await openEdit();
    await user.type(within(dialog).getByLabelText("How to say it"), text);
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("Use letters only, as it should sound, for example Yohann")).toBeInTheDocument();
    expect(sent.updated).toHaveLength(0);
  });

  it("says a contact that wasn't saved from a call is kept anyway", async () => {
    mock([JOHANN, { ...JOHANN, id: 2, name: "Caller Cy", source: "call" }]);
    const { dialog } = await openEdit();
    expect(within(dialog).getByText("The retention period never removes this contact, kept or not.")).toBeInTheDocument();
  });

  it("plays how a name is said", async () => {
    const sent = mock([JOHANN]);
    const play = vi.fn(() => Promise.resolve());
    vi.stubGlobal(
      "Audio",
      vi.fn(function () {
        return { play, pause: vi.fn(), addEventListener: vi.fn() };
      }),
    );
    URL.createObjectURL = vi.fn(() => "blob:say");
    URL.revokeObjectURL = vi.fn();
    const { user, dialog } = await openEdit();
    await user.type(within(dialog).getByLabelText("How to say it"), "Yohann");
    await user.click(within(dialog).getByRole("button", { name: "Play" }));
    await waitFor(() => expect(sent.said).toEqual([{ say_as: "Yohann" }]));
    await waitFor(() => expect(play).toHaveBeenCalled());
    vi.unstubAllGlobals();
  });

  it("uses a suggested way to say a name", async () => {
    const sent = mock([{ ...JOHANN, suggested_say_as: "Yohann" }]);
    const { user } = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    expect(await screen.findByText(/told Keeva it.s said/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Say Johann as Yohann" }));
    await waitFor(() => expect(sent.suggestions).toEqual([{ accept: true, field: "say_as" }]));
  });
});

describe("the name sounds card", () => {
  it("saves the whole list, and shows a 422 under the second row's name", async () => {
    const puts: unknown[] = [];
    mock([JOHANN]);
    server.use(
      http.get("/api/tenants/7/name-sounds", () => HttpResponse.json([{ name: "Dr Weber", say_as: "Vayber" }])),
      http.put("/api/tenants/7/name-sounds", async ({ request }) => {
        puts.push(await request.json());
        return HttpResponse.json(
          { detail: [{ loc: ["body", "items", 1, "name"], msg: "Dr Weber is already in the list.", type: "value_error" }] },
          { status: 422 },
        );
      }),
    );
    const { user } = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    const card = await screen.findByRole("region", { name: "How to say names" });
    expect(await within(card).findByDisplayValue("Dr Weber")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Add a name" }));
    await user.type(within(card).getByLabelText("Name 2"), "Dr Weber");
    await user.type(within(card).getByLabelText("Said as 2"), "Veber");
    await user.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(puts).toEqual([[{ name: "Dr Weber", say_as: "Vayber" }, { name: "Dr Weber", say_as: "Veber" }]]),
    );
    expect(await within(card).findByText("Dr Weber is already in the list.")).toBeInTheDocument();
    expect(within(card).getByLabelText("Name 2")).toHaveFocus();
  });

  it("keeps an unsaved edit when the list is fetched again", async () => {
    mock([JOHANN]);
    let calls = 0;
    server.use(
      http.get("/api/tenants/7/name-sounds", () => {
        calls++;
        return HttpResponse.json([{ name: "Dr Weber", say_as: "Vayber" }]);
      }),
    );
    const { user, queryClient } = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
    const card = await screen.findByRole("region", { name: "How to say names" });
    const field = await within(card).findByLabelText("Said as 1");
    await user.type(field, "x");
    await queryClient.invalidateQueries({ queryKey: ["contacts", "name-sounds", 7] });
    await waitFor(() => expect(calls).toBeGreaterThan(1));
    expect(within(card).getByLabelText("Said as 1")).toHaveValue("Vayberx");
  });

  describe("with a 422 on rows 1 and 3", () => {
    async function setup() {
      mock([JOHANN]);
      server.use(
        http.get("/api/tenants/7/name-sounds", () =>
          HttpResponse.json([
            { name: "A", say_as: "Aa" },
            { name: "B", say_as: "Bb" },
            { name: "C", say_as: "Cc" },
          ]),
        ),
        http.put("/api/tenants/7/name-sounds", () =>
          HttpResponse.json(
            {
              detail: [
                { loc: ["body", "items", 0, "name"], msg: "Bad first.", type: "value_error" },
                { loc: ["body", "items", 2, "name"], msg: "Bad third.", type: "value_error" },
              ],
            },
            { status: 422 },
          ),
        ),
      );
      const { user } = renderPage(<ContactsPage />, { path: "/settings/contacts", me: makeMe("admin") });
      const card = await screen.findByRole("region", { name: "How to say names" });
      await within(card).findByDisplayValue("Bb");
      await user.click(within(card).getByRole("button", { name: "Save" }));
      await within(card).findByText("Bad third.");
      return { user, card };
    }

    it("editing the first row keeps the third row's error", async () => {
      const { user, card } = await setup();
      await user.type(within(card).getByLabelText("Name 1"), "x");
      expect(within(card).queryByText("Bad first.")).not.toBeInTheDocument();
      expect(within(card).getByText("Bad third.")).toBeInTheDocument();
    });

    it("removing the first row moves the third row's error to the second", async () => {
      const { user, card } = await setup();
      await user.click(within(card).getByRole("button", { name: "Remove A" }));
      expect(within(card).queryByText("Bad first.")).not.toBeInTheDocument();
      expect(within(card).getByLabelText("Name 2")).toHaveAttribute("aria-invalid", "true");
      expect(within(card).getByLabelText("Name 1")).not.toHaveAttribute("aria-invalid", "true");
      expect(within(card).getByText("Bad third.")).toBeInTheDocument();
    });
  });
});
