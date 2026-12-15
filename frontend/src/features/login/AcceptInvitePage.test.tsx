import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { fieldError, server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { AcceptInvitePage } from "./AcceptInvitePage";
import { SigninContext } from "./signin-look";

const routes = [
  { path: "/set-password", element: <AcceptInvitePage /> },
  { path: "/login", element: <p>Login page</p> },
  { path: "/", element: <p>Overview page</p> },
];

// The invite email's link: the token sits after "#", so it never reaches a server log.
const TOKEN = "5.abc";
const NEW = "N3w-Passw0rd!xy";
const LINK_DEAD = "This link has expired or was already used.";
const PATH = `/set-password#token=${TOKEN}`;

type User = ReturnType<typeof renderRoutes>["user"];

async function choose(user: User, password = NEW, confirm = password) {
  await user.type(screen.getByLabelText("New password"), password);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Set password and join" }));
}

function mockInvite({
  needsPassword = true,
  email = "ana@harbourline.test",
  preview,
  accept = () => new HttpResponse(null, { status: 204 }),
}: {
  needsPassword?: boolean;
  email?: string;
  preview?: () => Response;
  accept?: (body: unknown, n: number) => Response;
} = {}) {
  const bodies: unknown[] = [];
  const previews: unknown[] = [];
  server.use(
    http.post("/auth/invite/preview", async ({ request }) => {
      previews.push(await request.json());
      return preview
        ? preview()
        : HttpResponse.json({ organisation: "Harbourline Logistics", email, needs_password: needsPassword });
    }),
    http.post("/auth/invite/accept", async ({ request }) => {
      bodies.push(await request.json());
      return accept(bodies.at(-1), bodies.length);
    }),
  );
  return { bodies, previews };
}

/** Ana, signed in, in Bluebay; after joining, Harbourline too. */
function anaMe(withHarbourline: boolean): Me {
  const me = makeMe("staff", { email: "ana@harbourline.test" });
  const bluebay = { tenant_id: 11, tenant_name: "Bluebay Clinic", role: "staff" as const, role_name: "Staff", time_zone: "Europe/London", extension: null };
  const harbourline = { tenant_id: 7, tenant_name: "Harbourline Logistics", role: "staff" as const, role_name: "Staff", time_zone: "Asia/Dubai", extension: null };
  return {
    ...me,
    memberships: withHarbourline ? [bluebay, harbourline] : [bluebay],
    active: { ...bluebay, capabilities: me.active!.capabilities, departments: null, appointments_enabled: true, branding: null },
  };
}

describe("AcceptInvitePage", () => {
  it("previews, then asks a new person for a password, and sends them to sign in", async () => {
    const console = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(globalThis.console, m));
    const { bodies, previews } = mockInvite();
    const { user, router } = renderRoutes(routes, { path: PATH, me: null });

    expect(await screen.findByRole("heading", { level: 1, name: /Harbourline Logistics/ })).toBeInTheDocument();
    expect(screen.getByLabelText("New password")).toBeInTheDocument();
    // Read once, then taken out of the address bar; never in the query string.
    await waitFor(() => expect(router.state.location.hash).toBe(""));
    expect(router.state.location.search).toBe("");
    expect(previews).toEqual([{ token: TOKEN }]);

    await choose(user);
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(bodies).toEqual([{ token: TOKEN, password: NEW }]);

    const stored = [...Object.values({ ...window.localStorage }), ...Object.values({ ...window.sessionStorage })];
    expect(stored.join(" ")).not.toContain(TOKEN);
    for (const spy of console) expect(JSON.stringify(spy.mock.calls)).not.toContain(TOKEN);
  });

  it("lets an existing account join without a password", async () => {
    const { bodies } = mockInvite({ needsPassword: false });
    const { user } = renderRoutes(routes, { path: PATH, me: null });
    await user.click(await screen.findByRole("button", { name: "Join Harbourline Logistics" }));
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(bodies).toEqual([{ token: TOKEN }]);
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
  });

  it("says when the link is dead", async () => {
    mockInvite({ preview: () => HttpResponse.json({ detail: LINK_DEAD }, { status: 400 }) });
    renderRoutes(routes, { path: PATH, me: null });
    expect(await screen.findByText(LINK_DEAD)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "This link can't be used" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute("href", "/login");
  });

  it("says so when the link has no token, and never asks the server", async () => {
    const { previews } = mockInvite();
    renderRoutes(routes, { path: "/set-password", me: null });
    expect(await screen.findByText("This link isn't complete. Open it from your invite email again.")).toBeInTheDocument();
    expect(previews).toEqual([]);
  });

  it("shows a password the rules refuse, and keeps the link", async () => {
    const rule = "Password needs at least 16 characters.";
    const { bodies } = mockInvite({
      accept: (_body, n) => (n === 1 ? fieldError("password", rule, 422) : new HttpResponse(null, { status: 204 })),
    });
    const { user } = renderRoutes(routes, { path: PATH, me: null });
    await screen.findByLabelText("New password");
    await choose(user);
    expect(await screen.findByText(rule)).toBeInTheDocument();
    expect(screen.getByLabelText("New password")).toHaveFocus();
    await user.clear(screen.getByLabelText("New password"));
    await user.clear(screen.getByLabelText("Confirm new password"));
    await choose(user, "A-much-longer-Passw0rd!");
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(bodies).toHaveLength(2);
  });

  it("offers the invited person a switch to the organisation", async () => {
    mockInvite({ needsPassword: false });
    let joined = false;
    server.use(http.get("/auth/me", () => HttpResponse.json(anaMe(joined))));
    const { user } = renderRoutes(routes, { path: PATH, me: anaMe(false) });
    const join = await screen.findByRole("button", { name: "Join Harbourline Logistics" });
    joined = true;
    await user.click(join);
    expect(await screen.findByRole("button", { name: "Switch to Harbourline Logistics" })).toBeInTheDocument();
  });

  it("doesn't offer a switch when the invite is for someone else", async () => {
    mockInvite({ needsPassword: false });
    const admin = makeMe("admin", { email: "admin@harbourline.test" });
    server.use(http.get("/auth/me", () => HttpResponse.json(admin)));
    const { user } = renderRoutes(routes, { path: PATH, me: admin });
    await user.click(await screen.findByRole("button", { name: "Join Harbourline Logistics" }));
    expect(await screen.findByText(/This invite is for ana@harbourline.test\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Switch to/ })).toBeNull();
  });
});

describe("AcceptInvitePage: from an organisation's sign-in page", () => {
  const ACME = { short: "acme", look: null, paths: { signIn: "/o/acme", forgot: "/o/acme/forgot-password" } };
  const branded = [
    {
      path: "/o/acme/set-password",
      element: (
        <SigninContext value={ACME}>
          <AcceptInvitePage />
        </SigninContext>
      ),
    },
    { path: "/o/acme", element: <p>Acme sign-in page</p> },
  ];

  it("sends a new person to that page to sign in", async () => {
    mockInvite();
    const { user, router } = renderRoutes(branded, { path: `/o/acme/set-password#token=${TOKEN}`, me: null });
    await screen.findByLabelText("New password");
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/o/acme");
    await choose(user);
    expect(await screen.findByText("Acme sign-in page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme");
  });

  it("points a dead link at that page", async () => {
    mockInvite({ preview: () => HttpResponse.json({ detail: LINK_DEAD }, { status: 400 }) });
    renderRoutes(branded, { path: `/o/acme/set-password#token=${TOKEN}`, me: null });
    expect(await screen.findByText(LINK_DEAD)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute("href", "/o/acme");
  });
});
