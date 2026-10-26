import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { fieldError, server } from "@/test/msw";
import { renderRoutes } from "@/test/render";
import { SetPasswordPage } from "./SetPasswordPage";

const routes = [
  { path: "/set-password", element: <SetPasswordPage /> },
  { path: "/login", element: <p>Login page</p> },
];

// The invite email's link: the token sits after "#", so it never reaches a server log.
const TOKEN = "42.Zm9vYmFyLXNlY3JldC10b2tlbg";
const NEW = "N3w-Passw0rd!xy";
const LINK_DEAD = "This link has expired or was already used.";

type User = ReturnType<typeof renderRoutes>["user"];

async function choose(user: User, password = NEW, confirm = password) {
  await user.type(screen.getByLabelText("New password"), password);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Set password" }));
}

function mockAccept(answer: (body: unknown, n: number) => Response) {
  const bodies: unknown[] = [];
  server.use(
    http.post("/auth/invite/accept", async ({ request }) => {
      bodies.push(await request.json());
      return answer(bodies.at(-1), bodies.length);
    }),
  );
  return bodies;
}

describe("SetPasswordPage", () => {
  it("reads token from the fragment, sets password, goes to sign in", async () => {
    const console = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(globalThis.console, m));
    const bodies = mockAccept(() => new HttpResponse(null, { status: 204 }));
    const { user, router } = renderRoutes(routes, { path: `/set-password#token=${TOKEN}`, me: null });

    expect(await screen.findByRole("heading", { level: 1, name: "Set your password" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe("Set your password · Keevah"));
    // Read once, then taken out of the address bar; never in the query string.
    await waitFor(() => expect(router.state.location.hash).toBe(""));
    expect(router.state.location.pathname).toBe("/set-password");
    expect(router.state.location.search).toBe("");
    expect(screen.getByLabelText("New password")).toHaveFocus();
    expect(screen.getByRole("list", { name: "Password requirements" })).toBeInTheDocument();

    await choose(user);
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(await screen.findByText("Password set. Sign in with your email and new password.")).toBeInTheDocument();
    expect(bodies).toEqual([{ token: TOKEN, password: NEW }]);

    // Never kept in the browser, never logged.
    const stored = [...Object.values({ ...window.localStorage }), ...Object.values({ ...window.sessionStorage })];
    expect(stored.join(" ")).not.toContain(TOKEN);
    for (const spy of console) expect(JSON.stringify(spy.mock.calls)).not.toContain(TOKEN);
  });

  it("expired link shows the plain message and a link to sign in", async () => {
    mockAccept(() => HttpResponse.json({ detail: LINK_DEAD }, { status: 400 }));
    const { user } = renderRoutes(routes, { path: `/set-password#token=${TOKEN}`, me: null });

    await screen.findByLabelText("New password");
    await choose(user);

    const heading = await screen.findByRole("heading", { level: 1, name: "This link can't be used" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByText(LINK_DEAD)).toBeInTheDocument();
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute("href", "/login");
  });

  it("weak password shows the rule and keeps the token", async () => {
    const rule = "Password needs at least 16 characters.";
    const bodies = mockAccept((_body, n) =>
      n === 1 ? fieldError("password", rule, 422) : new HttpResponse(null, { status: 204 }),
    );
    const { user } = renderRoutes(routes, { path: `/set-password#token=${TOKEN}`, me: null });

    await screen.findByLabelText("New password");
    await choose(user); // meets the usual rules, but this server asks for more
    expect(await screen.findByText(rule)).toBeInTheDocument();
    const password = screen.getByLabelText("New password");
    expect(password).toHaveAttribute("aria-invalid", "true");
    expect(password).toHaveFocus();
    expect(screen.queryByText(LINK_DEAD)).not.toBeInTheDocument();

    await user.clear(password);
    await user.clear(screen.getByLabelText("Confirm new password"));
    await choose(user, "A-much-longer-Passw0rd!");
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(bodies).toEqual([
      { token: TOKEN, password: NEW },
      { token: TOKEN, password: "A-much-longer-Passw0rd!" },
    ]);
  });

  it("says so when the link has no token, and offers sign in", async () => {
    let posted = false;
    mockAccept(() => {
      posted = true;
      return new HttpResponse(null, { status: 204 });
    });
    renderRoutes(routes, { path: "/set-password", me: null });

    expect(await screen.findByRole("heading", { level: 1, name: "This link can't be used" })).toBeInTheDocument();
    expect(screen.getByText("This link isn't complete. Open it from your invite email again.")).toBeInTheDocument();
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute("href", "/login");
    expect(posted).toBe(false);
  });

  it("explains too many tries", async () => {
    mockAccept(() => HttpResponse.json({ detail: "Rate limit exceeded" }, { status: 429 }));
    const { user } = renderRoutes(routes, { path: `/set-password#token=${TOKEN}`, me: null });

    await screen.findByLabelText("New password");
    await choose(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many tries. Wait a minute and try again.");
    expect(screen.getByLabelText("New password")).toBeInTheDocument();
  });
});
