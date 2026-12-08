import { screen, waitFor, within } from "@testing-library/react";
import { resetWidth, setWidth } from "@/test/width";
import { http, HttpResponse } from "msw";
import { useSearchParams } from "react-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { formatDate } from "@/lib/format";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Tenant } from "@/types/api";
import { DEFAULT_PERSONA, slugify } from "./tenant-form";
import { TenantsPage } from "./TenantsPage";

const tenants: Tenant[] = [
  makeTenant(),
  makeTenant({
    id: 8,
    name: "Globex",
    subdomain: "globex",
    pbx_host: "pbx.globex.test",
    department_extensions: {},
    is_active: false,
    created_at: "2026-08-15T12:00:00",
  }),
];

function SettingsMarker() {
  const [params] = useSearchParams();
  return <p>Settings for tenant {params.get("tenant_id")}</p>;
}

function renderTenants() {
  return renderRoutes(
    [
      { path: "/settings/organisations", element: <TenantsPage /> },
      { path: "/settings/receptionist", element: <SettingsMarker /> },
      { path: "/settings/phone-system", element: <SettingsMarker /> },
    ],
    { path: "/settings/organisations", me: makeMe("super_admin") },
  );
}

function mockList(list: Tenant[] = tenants) {
  server.use(http.get("/api/tenants", () => HttpResponse.json(list)));
}

async function fillRequired(dialog: HTMLElement, user: ReturnType<typeof renderTenants>["user"]) {
  await user.type(within(dialog).getByLabelText("Name"), "Wayne Enterprises Ltd.");
  await user.type(within(dialog).getByLabelText("PBX host / IP"), "10.1.2.3");
  await user.type(within(dialog).getByLabelText("AMI username"), "receptionist");
  await user.type(within(dialog).getByLabelText("AMI password"), "s3cret!");
}

describe("TenantsPage", () => {
  it("lists organisations with their PBX, departments, status and a Configure link", async () => {
    mockList();
    renderTenants();
    const table = await screen.findByRole("table", { name: "Organisations" });

    const acme = within(table).getByRole("row", { name: /Acme Corp/ });
    expect(within(acme).getByText("acme")).toBeInTheDocument();
    expect(within(acme).getByText("10.0.0.5:5038")).toBeInTheDocument();
    expect(within(acme).getByText("2")).toBeInTheDocument();
    expect(within(acme).getByText("Active")).toBeInTheDocument();
    expect(within(acme).getByText(formatDate("2026-09-01T09:00:00"))).toBeInTheDocument();
    expect(within(acme).getByRole("link", { name: "Configure Acme Corp" })).toHaveAttribute(
      "href",
      "/settings/receptionist?tenant_id=7",
    );

    const globex = within(table).getByRole("row", { name: /Globex/ });
    expect(within(globex).getByText("Inactive")).toBeInTheDocument();
    expect(within(globex).getByRole("link", { name: "Configure Globex" })).toHaveAttribute(
      "href",
      "/settings/receptionist?tenant_id=8",
    );
  });

  it("flags an organisation that needs an owner", async () => {
    mockList([makeTenant({ needs_owner: true }), makeTenant({ id: 8, name: "Globex", subdomain: "globex" })]);
    renderTenants();
    const table = await screen.findByRole("table", { name: "Organisations" });
    expect(within(within(table).getByRole("row", { name: /Acme Corp/ })).getByText("Needs an owner")).toBeInTheDocument();
    expect(within(within(table).getByRole("row", { name: /Globex/ })).queryByText("Needs an owner")).toBeNull();
  });

  it("searches by PBX host and sorts by created date", async () => {
    mockList();
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });

    await user.type(screen.getByRole("searchbox", { name: "Search organisations" }), "globex.test");
    expect(screen.queryByRole("row", { name: /Acme Corp/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 2 organisations")).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: "Search organisations" }));

    const created = screen.getByRole("columnheader", { name: /Created/ });
    await user.click(within(created).getByRole("button"));
    expect(created).toHaveAttribute("aria-sort", "ascending");
    const firstRow = screen.getAllByRole("row")[1];
    expect(firstRow).toHaveTextContent("Globex");
  });

  it("offers to create the first organisation when there are none", async () => {
    mockList([]);
    const { user } = renderTenants();
    expect(await screen.findByText("No organisations yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create the first organisation" }));
    expect(await screen.findByRole("dialog", { name: "New organisation" })).toBeInTheDocument();
  });
});

describe("NewTenantDialog", () => {
  it("creates an organisation with its first owner invited", async () => {
    mockList();
    let createBody: { owner?: unknown } = {};
    server.use(
      http.post("/api/tenants", async ({ request }) => {
        createBody = (await request.json()) as { owner?: unknown };
        return HttpResponse.json(makeTenant({ id: 42, name: "Bluebay Clinic", needs_owner: true }), { status: 201 });
      }),
    );
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });
    await fillRequired(dialog, user);
    expect(within(dialog).getByRole("group", { name: "First owner" })).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Owner's email"), "ana@bluebay.test");
    await user.type(within(dialog).getByLabelText("Owner's full name"), "Ana Kaya");
    expect(within(dialog).getByRole("checkbox", { name: /Email an invite/ })).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));
    await screen.findByText("Settings for tenant 42");
    expect(createBody.owner).toEqual({ email: "ana@bluebay.test", full_name: "Ana Kaya", invite: true });
  });

  it("asks for the owner's name too once an email is given", async () => {
    mockList();
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });
    await fillRequired(dialog, user);
    await user.type(within(dialog).getByLabelText("Owner's email"), "ana@bluebay.test");
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));
    expect(await within(dialog).findByText("Enter their full name, or leave both blank.")).toBeInTheDocument();
  });

  it("posts the payload with an auto-suggested subdomain and opens the new organisation's settings", async () => {
    mockList();
    let body: unknown;
    server.use(
      http.post("/api/tenants", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeTenant({ id: 42, name: "Wayne Enterprises Ltd." }), { status: 201 });
      }),
    );
    const { user, router } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });

    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });
    expect(within(dialog).getByRole("group", { name: "Organisation" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "PBX connection" })).toBeInTheDocument();
    expect(within(dialog).getByRole("group", { name: "Receptionist" })).toBeInTheDocument();
    expect(within(dialog).getByLabelText("AMI port")).toHaveValue(5038);
    expect(within(dialog).getByLabelText("Fallback extension")).toHaveValue("0");
    expect(within(dialog).getByText(`${DEFAULT_PERSONA.length} / 20,000`)).toBeInTheDocument();

    await fillRequired(dialog, user);
    expect(within(dialog).getByLabelText("Subdomain")).toHaveValue("wayne-enterprises-ltd");
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));

    expect(await screen.findByText("Settings for tenant 42")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/phone-system");
    expect(router.state.location.search).toBe("?tenant_id=42");
    expect(screen.getByText("Organisation created. Connect its phone system next.")).toBeInTheDocument();
    expect(body).toEqual({
      name: "Wayne Enterprises Ltd.",
      subdomain: "wayne-enterprises-ltd",
      pbx_host: "10.1.2.3",
      pbx_port: 5038,
      ami_username: "receptionist",
      ami_password: "s3cret!",
      ai_persona_prompt: DEFAULT_PERSONA,
      ai_fallback_extension: "0",
      department_extensions: {},
    });
  });

  it("lower-cases a typed subdomain and stops following the name once edited", async () => {
    mockList();
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });

    const name = within(dialog).getByLabelText("Name");
    const subdomain = within(dialog).getByLabelText("Subdomain");
    await user.type(name, "Acme");
    expect(subdomain).toHaveValue("acme");
    await user.clear(subdomain);
    await user.type(subdomain, "My-Acme");
    expect(subdomain).toHaveValue("my-acme");
    await user.type(name, " Holdings");
    expect(subdomain).toHaveValue("my-acme");
  });

  it("blocks invalid fields client-side, mirroring the backend patterns", async () => {
    mockList();
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });

    await fillRequired(dialog, user);
    const subdomain = within(dialog).getByLabelText("Subdomain");
    await user.clear(subdomain);
    await user.type(subdomain, "-bad-");
    const port = within(dialog).getByLabelText("AMI port");
    await user.clear(port);
    await user.type(port, "70000");
    const extension = within(dialog).getByLabelText("Fallback extension");
    await user.clear(extension);
    await user.type(extension, "12a");
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));

    expect(
      await within(dialog).findByText(
        "Use lowercase letters, digits and hyphens, and start and end with a letter or digit.",
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Enter a port between 1 and 65535.")).toBeInTheDocument();
    expect(within(dialog).getByText("Use digits only, up to 15.")).toBeInTheDocument();
    expect(subdomain).toHaveFocus();
  });

  it("shows a taken subdomain (409) on the subdomain field", async () => {
    mockList();
    server.use(http.post("/api/tenants", () => HttpResponse.json({ detail: "Subdomain already in use" }, { status: 409 })));
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });

    await fillRequired(dialog, user);
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));

    expect(await within(dialog).findByText("That subdomain is already in use.")).toBeInTheDocument();
    const subdomain = within(dialog).getByLabelText("Subdomain");
    expect(subdomain).toHaveAttribute("aria-invalid", "true");
    expect(subdomain).toHaveFocus();
    await waitFor(() => expect(screen.getByRole("dialog", { name: "New organisation" })).toBeInTheDocument());
  });

  it("maps 422 field errors onto the form", async () => {
    mockList();
    server.use(
      http.post("/api/tenants", () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "pbx_host"], msg: "String should match pattern", type: "string_pattern_mismatch" }] },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderTenants();
    await screen.findByRole("table", { name: "Organisations" });
    await user.click(screen.getByRole("button", { name: "New organisation" }));
    const dialog = await screen.findByRole("dialog", { name: "New organisation" });

    await fillRequired(dialog, user);
    await user.click(within(dialog).getByRole("button", { name: "Create organisation" }));

    expect(await within(dialog).findByText("String should match pattern")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("PBX host / IP")).toHaveAttribute("aria-invalid", "true");
    expect(within(dialog).getByLabelText("PBX host / IP")).toHaveFocus();
  });
});

describe("slugify", () => {
  it("makes a valid subdomain from a name", () => {
    expect(slugify("  Café Zürich & Co. ")).toBe("cafe-zurich-co");
    expect(slugify("---")).toBe("");
    expect(slugify("a".repeat(70))).toHaveLength(63);
    expect(slugify(`${"a".repeat(62)} b`)).toBe("a".repeat(62));
  });
});

describe("TenantsPage: on phones (#56)", () => {
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  it("lists organisations as rows linking to their settings, with no table", async () => {
    mockList();
    renderTenants();
    await screen.findByText("Acme Corp");
    expect(screen.queryByRole("table")).toBeNull();
    const row = screen.getByText("Acme Corp").closest("li")!;
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/settings/receptionist?tenant_id=7");
    expect(within(row).getByText("acme")).toBeInTheDocument();
    expect(screen.getByText("Sort by")).toBeInTheDocument();
  });

  it("Show details selects the organisation in the inspector", async () => {
    mockList();
    server.use(http.get("/api/tenants/:id", ({ params }) => HttpResponse.json(tenants.find((t) => t.id === Number(params.id)))));
    const { user, router } = renderTenants();
    await screen.findByText("Globex");
    await user.click(screen.getByRole("button", { name: "Actions for Globex" }));
    await user.click(await screen.findByRole("menuitem", { name: "Show details" }));
    expect(router.state.location.search).toBe("?tenant_id=8");
    expect(await screen.findByRole("heading", { level: 2, name: "Globex" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Globex" })).toHaveFocus());
  });

  it("the status chip filters the rows", async () => {
    mockList();
    const { user } = renderTenants();
    await screen.findByText("Globex");
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("combobox", { name: "Filter by status" }));
    await user.click(await screen.findByRole("option", { name: "Inactive" }));
    await user.click(screen.getByRole("button", { name: "Show organisations" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("Deactivated", { selector: "span.font-medium" })).toBeInTheDocument();
    expect(screen.queryByText("Acme Corp")).toBeNull();
    expect(screen.getByText("Globex")).toBeInTheDocument();
  });
});

describe("TenantsPage: at 1024 px", () => {
  beforeEach(() => setWidth(1024));
  afterEach(() => resetWidth());
  it("still has the table", async () => {
    mockList();
    renderTenants();
    expect(await screen.findByRole("table", { name: "Organisations" })).toBeInTheDocument();
  });
});

describe("TenantsPage: tap targets", () => {
  afterEach(() => resetWidth());

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, New organisation and the find box have min-h-11: %s", async (width, expected) => {
    setWidth(width);
    mockList();
    renderTenants();
    await screen.findByText("Acme Corp");
    const search = screen.getAllByRole("searchbox")[0]!;
    for (const el of [screen.getAllByRole("button", { name: "New organisation" })[0]!, search]) {
      expect(el.classList.contains("min-h-11")).toBe(expected);
    }
  });
});
