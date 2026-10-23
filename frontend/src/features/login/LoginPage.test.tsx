import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { sessionFlag } from "@/lib/session";
import { LoginPage } from "./LoginPage";

const routes = [
  { path: "/login", element: <LoginPage /> },
  { path: "/", element: <p>Overview page</p> },
  { path: "/call-logs", element: <p>Call logs page</p> },
];

describe("LoginPage", () => {
  it("validates fields before sending anything", async () => {
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your work email.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(screen.getByLabelText("Work email")).toHaveAttribute("aria-invalid", "true");
  });

  it("signs in, loads the user, and returns to ?next", async () => {
    const me = makeMe("viewer");
    let body: unknown;
    server.use(
      http.post("/auth/login", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ message: "Login successful" });
      }),
      http.get("/auth/me", () => HttpResponse.json(me)),
    );
    const { user, router } = renderRoutes(routes, { path: "/login?next=%2Fcall-logs", me: null });
    expect(screen.getByText("Sign in to continue where you left off.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Work email"), "vic@example.com");
    await user.type(screen.getByLabelText("Password"), "Correct-Horse-1!");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Call logs page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/call-logs");
    expect(body).toEqual({ email: "vic@example.com", password: "Correct-Horse-1!" });
    expect(sessionFlag.get()).toBe(true);
  });

  it.each([
    [401, "That email and password don't match an active account."],
    [429, "Too many sign-in attempts. Wait a minute and try again."],
    [403, "Your sign-in form expired. Reload the page and try again."],
  ])("explains a %s from the server", async (status, message) => {
    server.use(http.post("/auth/login", () => HttpResponse.json({ detail: "x" }, { status })));
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await user.type(screen.getByLabelText("Work email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "whatever");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("ignores an off-site ?next", async () => {
    server.use(
      http.post("/auth/login", () => HttpResponse.json({})),
      http.get("/auth/me", () => HttpResponse.json(makeMe())),
    );
    const { user, router } = renderRoutes(routes, { path: "/login?next=%2F%2Fevil.com", me: null });
    await user.type(screen.getByLabelText("Work email"), "a@b.co");
    await user.type(screen.getByLabelText("Password"), "whatever");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("sends an already signed-in user straight on", async () => {
    renderRoutes(routes, { path: "/login?next=%2Fcall-logs", me: makeMe() });
    expect(await screen.findByText("Call logs page")).toBeInTheDocument();
  });
});
