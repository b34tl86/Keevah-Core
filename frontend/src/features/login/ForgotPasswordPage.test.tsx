import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { fieldError, server } from "@/test/msw";
import { renderRoutes } from "@/test/render";
import { ForgotPasswordPage } from "./ForgotPasswordPage";
import { SigninContext } from "./signin-look";

const routes = [
  { path: "/forgot-password", element: <ForgotPasswordPage /> },
  { path: "/login", element: <p>Login page</p> },
];

const EMAIL = "vic@example.com";
const NEW = "N3w-Passw0rd!xy";
const SENT = "If that address belongs to an active account, we've emailed a code. It works for 15 minutes.";
const NOT_SET_UP = "Password reset by email isn't set up. Ask an administrator to reset your password.";

type User = ReturnType<typeof renderRoutes>["user"];

function mockRequest() {
  const requests: unknown[] = [];
  server.use(
    http.post("/auth/password-reset/request", async ({ request }) => {
      requests.push(await request.json());
      return HttpResponse.json({ message: SENT }, { status: 202 });
    }),
  );
  return requests;
}

async function requestCode(user: User, email = EMAIL) {
  await user.type(screen.getByLabelText("Work email"), email);
  await user.click(screen.getByRole("button", { name: "Send code" }));
  await screen.findByText(SENT);
}

async function fillReset(user: User, code: string, password = NEW, confirm = password) {
  await user.type(screen.getByLabelText("Code from the email"), code);
  await user.type(screen.getByLabelText("New password"), password);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Change password" }));
}

describe("ForgotPasswordPage", () => {
  it("emails a code, sets the new password, and goes back to sign in", async () => {
    const requests = mockRequest();
    let confirmed: unknown;
    server.use(
      http.post("/auth/password-reset/confirm", async ({ request }) => {
        confirmed = await request.json();
        return HttpResponse.json({ message: "Password changed. Sign in with your new password." });
      }),
    );
    const { user, router } = renderRoutes(routes, { path: "/forgot-password", me: null });
    expect(screen.getByRole("heading", { level: 1, name: "Reset your password" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe("Reset your password · Keevah"));
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/login");

    await requestCode(user);
    expect(requests).toEqual([{ email: EMAIL }]);
    expect(screen.getByLabelText("Code from the email")).toHaveFocus();
    expect(screen.getByRole("list", { name: "Password requirements" })).toBeInTheDocument();

    await fillReset(user, "123456");
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(await screen.findByText("Password changed. Sign in with your new password.")).toBeInTheDocument();
    expect(confirmed).toEqual({ email: EMAIL, code: "123456", new_password: NEW });
  });

  it("checks the new password and its confirmation before sending", async () => {
    mockRequest();
    let sent = false;
    server.use(
      http.post("/auth/password-reset/confirm", () => {
        sent = true;
        return HttpResponse.json({ message: "ok" });
      }),
    );
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);
    await fillReset(user, "12345", "short", "other");
    expect(await screen.findByText("The code is 6 digits.")).toBeInTheDocument();
    expect(screen.getByText(/^Password needs at least 12 characters/)).toBeInTheDocument();
    expect(screen.getByText("The passwords don't match.")).toBeInTheDocument();
    expect(sent).toBe(false);
  });

  it("asks for the same password again when the confirmation is left empty", async () => {
    mockRequest();
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);
    await user.type(screen.getByLabelText("Code from the email"), "123456");
    await user.type(screen.getByLabelText("New password"), NEW);
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("The passwords don't match.")).toBeInTheDocument();
    expect(screen.getByLabelText("Confirm new password")).toHaveAttribute("aria-invalid", "true");
  });

  it("shows and hides each new password on its own", async () => {
    mockRequest();
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);
    const toggles = screen.getAllByRole("button", { name: "Show password" });
    expect(toggles).toHaveLength(2);
    await user.click(toggles[1]!);
    expect(screen.getByLabelText("Confirm new password")).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("New password")).toHaveAttribute("type", "password");
  });

  it("says so when password reset by email isn't set up", async () => {
    server.use(
      http.post("/auth/password-reset/request", () => HttpResponse.json({ detail: NOT_SET_UP }, { status: 503 })),
    );
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await user.type(screen.getByLabelText("Work email"), EMAIL);
    await user.click(screen.getByRole("button", { name: "Send code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(NOT_SET_UP);
    expect(screen.getByLabelText("Work email")).toBeInTheDocument();
    expect(screen.queryByText(SENT)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/login");
  });

  it("explains the rate limit", async () => {
    server.use(
      http.post("/auth/password-reset/request", () =>
        HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429 }),
      ),
    );
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await user.type(screen.getByLabelText("Work email"), EMAIL);
    await user.click(screen.getByRole("button", { name: "Send code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests. Wait a minute and try again.");
  });

  it("shows a wrong or expired code on the code field", async () => {
    mockRequest();
    server.use(
      http.post("/auth/password-reset/confirm", () => fieldError("code", "That code is wrong or has expired.")),
    );
    const { user, router } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);
    await fillReset(user, "000000");
    expect(await screen.findByText("That code is wrong or has expired.")).toBeInTheDocument();
    const field = screen.getByLabelText("Code from the email");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveFocus();
    expect(screen.queryByText("Please fix the highlighted fields.")).not.toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/forgot-password");
  });

  it("puts the server's password rules on the new password field", async () => {
    mockRequest();
    server.use(
      http.post("/auth/password-reset/confirm", () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "new_password"], msg: "Value error, That password is too common." }] },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);
    await fillReset(user, "123456");
    expect(await screen.findByText("That password is too common.")).toBeInTheDocument();
    expect(screen.getByLabelText("New password")).toHaveAttribute("aria-invalid", "true");
  });

  it("sends a new code, and goes back for a different email", async () => {
    const requests = mockRequest();
    const { user } = renderRoutes(routes, { path: "/forgot-password", me: null });
    await requestCode(user);

    await user.click(screen.getByRole("button", { name: "Send a new code" }));
    await waitFor(() => expect(requests).toHaveLength(2));
    expect(requests[1]).toEqual({ email: EMAIL });

    await user.click(screen.getByRole("button", { name: "Use a different email" }));
    expect(screen.getByLabelText("Work email")).toHaveValue(EMAIL);
    expect(screen.getByRole("button", { name: "Send code" })).toBeInTheDocument();
  });
});

describe("ForgotPasswordPage: from an organisation's sign-in page", () => {
  const ACME = { short: "acme", look: null, paths: { signIn: "/o/acme", forgot: "/o/acme/forgot-password" } };
  const branded = [
    {
      path: "/o/acme/forgot-password",
      element: (
        <SigninContext value={ACME}>
          <ForgotPasswordPage />
        </SigninContext>
      ),
    },
    { path: "/o/acme", element: <p>Acme sign-in page</p> },
  ];

  it("goes back to that page, after the change too", async () => {
    mockRequest();
    server.use(http.post("/auth/password-reset/confirm", () => HttpResponse.json({ message: "ok" })));
    const { user, router } = renderRoutes(branded, { path: "/o/acme/forgot-password", me: null });
    expect(screen.getByRole("link", { name: "Back to sign in" })).toHaveAttribute("href", "/o/acme");
    await requestCode(user);
    await fillReset(user, "123456");
    expect(await screen.findByText("Acme sign-in page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme");
  });
});
