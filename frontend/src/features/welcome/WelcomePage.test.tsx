import { screen, waitFor } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { LoginPage } from "@/features/login/LoginPage";
import { fieldError, server } from "@/test/msw";
import type { GeminiKeyState } from "@/features/system/api";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import { WelcomePage } from "./WelcomePage";

const routes = [
  { path: "/welcome", element: <WelcomePage /> },
  { path: "/login", element: <LoginPage /> },
  { path: "/", element: <p>Dashboard</p> },
  { path: "/settings/reception", element: <p>Reception settings</p> },
];

const CODE = "K7QF-M2XA-9PLD";
const PASSWORD = "N3w-Passw0rd!xy";
const NO_KEY: GeminiKeyState = { configured: false, source: null, last4: null };

type User = ReturnType<typeof renderRoutes>["user"];

/** Like the server: first_run until the first account exists (the first POST /auth/first-run that succeeds). */
function mockFirstRun({ codeRequired = true } = {}) {
  const state = { done: false };
  server.use(
    http.get("/auth/options", () =>
      HttpResponse.json({
        password_reset: false,
        invites: false,
        first_run: !state.done,
        setup_code_required: codeRequired && !state.done,
      }),
    ),
  );
  return state;
}

function mockSignedInSetup({ key = NO_KEY, tenants = [] as unknown[] }: { key?: GeminiKeyState; tenants?: unknown[] } = {}) {
  server.use(
    http.get("/api/system/gemini-key", () => HttpResponse.json(key)),
    http.get("/api/tenants", () => HttpResponse.json(tenants)),
  );
}

async function fillAccount(user: User) {
  await user.type(screen.getByLabelText("Your name"), "Rana Haddad");
  await user.type(screen.getByLabelText("Work email"), "rana@example.com");
  await user.type(screen.getByLabelText("New password"), PASSWORD);
  await user.type(screen.getByLabelText("Confirm new password"), PASSWORD);
  await user.click(screen.getByRole("button", { name: "Create account" }));
}

describe("WelcomePage: the first account", () => {
  it("takes the setup code from the installer's link, creates the account, signs in and moves on", async () => {
    const firstRun = mockFirstRun();
    mockSignedInSetup();
    const bodies: unknown[] = [];
    server.use(
      http.post("/auth/first-run", async ({ request }) => {
        bodies.push(await request.json());
        firstRun.done = true;
        return HttpResponse.json({ email: "rana@example.com" }, { status: 201 });
      }),
      http.post("/auth/login", () => HttpResponse.json({ status: "signed_in", redirect: "/" })),
      // Slower than /auth/options, as on a real server: nothing may act on "set up, not signed in" meanwhile.
      http.get("/auth/me", async () => {
        await delay(60);
        return HttpResponse.json(makeMe("super_admin"));
      }),
    );
    const { user, router } = renderRoutes(routes, { path: `/welcome#code=${CODE}`, me: null });

    expect(await screen.findByRole("heading", { level: 1, name: "Welcome to Keevah" })).toBeInTheDocument();
    expect(screen.getByText("Step 1 of 3")).toBeInTheDocument();
    // Read once, then out of the address bar.
    await waitFor(() => expect(router.state.location.hash).toBe(""));
    expect(screen.getByLabelText("Setup code")).toHaveValue(CODE);

    await fillAccount(user);
    expect(await screen.findByRole("heading", { level: 1, name: "Connect Google Gemini" })).toBeInTheDocument();
    // Straight on to step 2: never by way of the sign-in page (which would send a signed-in admin to the dashboard).
    expect(router.state.location.pathname).toBe("/welcome");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(router.state.location.pathname).toBe("/welcome");
    expect(screen.getByRole("heading", { level: 1, name: "Connect Google Gemini" })).toBeInTheDocument();
    expect(bodies).toEqual([
      { setup_code: CODE, full_name: "Rana Haddad", email: "rana@example.com", password: PASSWORD },
    ]);
  });

  it("hands over to the sign-in page when two-step sign-in must be set up first, and it stays there", async () => {
    const firstRun = mockFirstRun({ codeRequired: false });
    server.use(
      http.post("/auth/first-run", () => {
        firstRun.done = true;
        return HttpResponse.json({ email: "rana@example.com" }, { status: 201 });
      }),
      http.post("/auth/login", () => HttpResponse.json({ status: "two_step_setup_required" })),
    );
    const { user, router } = renderRoutes(routes, { path: "/welcome", me: null });

    await screen.findByLabelText("Your name");
    await fillAccount(user);
    expect(await screen.findByText("Your account is ready. Sign in to finish setting up.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe("?next=%2Fwelcome");
  });

  it("asks for the code when the link didn't carry it, and shows a wrong one under the field", async () => {
    mockFirstRun();
    server.use(
      http.post("/auth/first-run", () =>
        fieldError("setup_code", "That setup code isn't right. It was shown at the end of the installation.", 403),
      ),
    );
    const { user } = renderRoutes(routes, { path: "/welcome", me: null });

    const code = await screen.findByLabelText("Setup code");
    expect(code).toHaveValue("");
    await fillAccount(user);
    expect(await screen.findByText("Enter the setup code from the end of the installation.")).toBeInTheDocument();

    await user.type(code, "AAAA-BBBB-CCCC");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/That setup code isn't right/)).toBeInTheDocument();
    expect(code).toHaveFocus();
  });

  it("has no code field when the server needs none", async () => {
    mockFirstRun({ codeRequired: false });
    renderRoutes(routes, { path: "/welcome", me: null });
    expect(await screen.findByLabelText("Your name")).toBeInTheDocument();
    expect(screen.queryByLabelText("Setup code")).not.toBeInTheDocument();
  });

  it("sends people to sign in once Keevah is set up, then back here for any step still to do", async () => {
    server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: false, invites: false, first_run: false })));
    const { router } = renderRoutes(routes, { path: "/welcome", me: null });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.search).toBe("?next=%2Fwelcome");
  });

  it("the sign-in page sends people here while nobody can sign in", async () => {
    mockFirstRun();
    const { router } = renderRoutes(routes, { path: "/login", me: null });
    await waitFor(() => expect(router.state.location.pathname).toBe("/welcome"));
    expect(await screen.findByRole("heading", { level: 1, name: "Welcome to Keevah" })).toBeInTheDocument();
  });
});

describe("WelcomePage: signed in as the super admin", () => {
  it("saves the Gemini key, then offers the first organisation", async () => {
    mockSignedInSetup();
    const keys: unknown[] = [];
    server.use(
      http.put("/api/system/gemini-key", async ({ request }) => {
        keys.push(await request.json());
        return HttpResponse.json({ configured: true, source: "dashboard", last4: "WXYZ" });
      }),
    );
    const { user } = renderRoutes(routes, { path: "/welcome", me: makeMe("super_admin") });

    const field = await screen.findByLabelText("Gemini API key");
    expect(field).toHaveFocus();
    await user.type(field, "AIzaSyD-new-key_0123456789abcdefWXYZ");
    await user.click(screen.getByRole("button", { name: "Save key" }));

    const heading = await screen.findByRole("heading", { level: 1, name: "Add your first organisation" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(keys).toEqual([{ api_key: "AIzaSyD-new-key_0123456789abcdefWXYZ" }]);
    expect(screen.getByRole("link", { name: "Skip for now and open the dashboard" })).toHaveAttribute("href", "/");
  });

  it("shows Google refusing the key under the field", async () => {
    mockSignedInSetup();
    server.use(
      http.put("/api/system/gemini-key", () => fieldError("api_key", "Google refused this key.", 422)),
    );
    const { user } = renderRoutes(routes, { path: "/welcome", me: makeMe("super_admin") });

    await user.type(await screen.findByLabelText("Gemini API key"), "AIzaSyD-new-key_0123456789abcdefWXYZ");
    await user.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByText("Google refused this key.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Connect Google Gemini" })).toBeInTheDocument();
  });

  it("lets the key wait", async () => {
    mockSignedInSetup();
    const { user } = renderRoutes(routes, { path: "/welcome", me: makeMe("super_admin") });
    await user.click(await screen.findByRole("button", { name: "I'll add it later" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Add your first organisation" })).toBeInTheDocument();
  });

  it("skips what is already done: a key from the server's .env, and an organisation", async () => {
    mockSignedInSetup({ key: { configured: true, source: "server", last4: "abcd" }, tenants: [makeTenant()] });
    const { router } = renderRoutes(routes, { path: "/welcome", me: makeMe("super_admin") });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("isn't for anyone else", async () => {
    const { router } = renderRoutes(routes, { path: "/welcome", me: makeMe("admin") });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });
});
