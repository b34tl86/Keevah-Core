import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { sessionFlag } from "@/lib/session";
import { signInOptionsQuery } from "./api";
import { SigninContext } from "./signin-look";
import { LoginPage } from "./LoginPage";

// The QR library is its own lazy chunk; a stand-in keeps the test about the flow.
vi.mock("@/components/common/QrCode", () => ({ default: () => <div>QR code</div> }));

const routes = [
  { path: "/login", element: <LoginPage /> },
  { path: "/forgot-password", element: <p>Forgot password page</p> },
  { path: "/", element: <p>Overview page</p> },
  { path: "/call-logs", element: <p>Call logs page</p> },
];

const EMAIL = "ada@example.com";
const PASSWORD = "Correct-Horse-1!";
const RECOVERY_CODES = Array.from({ length: 10 }, (_, i) => `ABCDE-${String(10000 + i)}`);

const signedInResponse = () => HttpResponse.json({ status: "signed_in", message: "Login successful", redirect: "/" });
const twoStepRequired = () =>
  http.post("/auth/login", () => HttpResponse.json({ status: "two_step_required", methods: ["totp", "recovery_code"] }));

type User = ReturnType<typeof renderRoutes>["user"];

async function enterPassword(user: User, email = EMAIL, password = PASSWORD) {
  await user.type(screen.getByLabelText("Work email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

beforeEach(() => {
  server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: false })));
});

describe("LoginPage: password", () => {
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
        return signedInResponse();
      }),
      http.get("/auth/me", () => HttpResponse.json(me)),
    );
    const { user, router } = renderRoutes(routes, { path: "/login?next=%2Fcall-logs", me: null });
    expect(screen.getByText("Sign in to continue where you left off.")).toBeInTheDocument();
    await enterPassword(user, "vic@example.com");
    expect(await screen.findByText("Call logs page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/call-logs");
    expect(body).toEqual({ email: "vic@example.com", password: PASSWORD });
    expect(sessionFlag.get()).toBe(true);
  });

  it.each([
    [401, "That email and password don't match an active account."],
    [429, "Too many sign-in attempts. Wait a minute and try again."],
    [403, "Your sign-in form expired. Reload the page and try again."],
  ])("explains a %s from the server", async (status, message) => {
    server.use(http.post("/auth/login", () => HttpResponse.json({ detail: "x" }, { status })));
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user, "a@b.co", "whatever");
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("says how long an account lockout lasts", async () => {
    const detail = "Too many failed sign-in attempts. Try again in 12 minutes.";
    server.use(http.post("/auth/login", () => HttpResponse.json({ detail }, { status: 429 })));
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user, "a@b.co", "whatever");
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });

  it("ignores an off-site ?next", async () => {
    server.use(
      http.post("/auth/login", () => signedInResponse()),
      http.get("/auth/me", () => HttpResponse.json(makeMe())),
    );
    const { user, router } = renderRoutes(routes, { path: "/login?next=%2F%2Fevil.com", me: null });
    await enterPassword(user, "a@b.co", "whatever");
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("sends an already signed-in user straight on", async () => {
    renderRoutes(routes, { path: "/login?next=%2Fcall-logs", me: makeMe() });
    expect(await screen.findByText("Call logs page")).toBeInTheDocument();
  });

  it("offers 'Forgot password?' when password reset by email is set up", async () => {
    server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: true })));
    const { user, router } = renderRoutes(routes, { path: "/login", me: null });
    const link = await screen.findByRole("link", { name: "Forgot password?" });
    expect(link).toHaveAttribute("href", "/forgot-password");
    await user.click(link);
    expect(await screen.findByText("Forgot password page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/forgot-password");
  });

  it("leaves out 'Forgot password?' when it isn't", async () => {
    const { queryClient } = renderRoutes(routes, { path: "/login", me: null });
    await waitFor(() => expect(queryClient.getQueryState(signInOptionsQuery().queryKey)?.status).toBe("success"));
    expect(screen.queryByRole("link", { name: "Forgot password?" })).not.toBeInTheDocument();
  });
});

describe("LoginPage: two-step code", () => {
  it("asks for the app's code after the password, then signs in", async () => {
    let body: unknown;
    server.use(
      twoStepRequired(),
      http.post("/auth/login/verify", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "signed_in", redirect: "/", recovery_codes_remaining: null });
      }),
      http.get("/auth/me", () => HttpResponse.json(makeMe("admin"))),
    );
    const { user, router } = renderRoutes(routes, { path: "/login?next=%2Fcall-logs", me: null });
    await enterPassword(user);

    expect(await screen.findByRole("heading", { level: 1, name: "Enter your code" })).toBeInTheDocument();
    expect(screen.getByText("Open your authenticator app and enter the 6-digit code for Keevah.")).toBeInTheDocument();
    const field = screen.getByLabelText("6-digit code");
    expect(field).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter the 6-digit code from your app.")).toBeInTheDocument();
    expect(sessionFlag.get()).toBe(false);

    await user.type(field, "123456");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Call logs page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/call-logs");
    expect(body).toEqual({ code: "123456", method: "totp" });
    expect(sessionFlag.get()).toBe(true);
  });

  it("takes a recovery code instead, and warns when only a few are left", async () => {
    let body: unknown;
    server.use(
      twoStepRequired(),
      http.post("/auth/login/verify", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "signed_in", redirect: "/", recovery_codes_remaining: 2 });
      }),
      http.get("/auth/me", () => HttpResponse.json(makeMe("admin"))),
    );
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);

    await user.click(await screen.findByRole("button", { name: "Use a recovery code instead" }));
    expect(screen.getByLabelText("Recovery code")).toHaveFocus();
    expect(screen.getByText(/Enter one of the recovery codes you saved/)).toBeInTheDocument();
    // And back again.
    await user.click(screen.getByRole("button", { name: "Use a code from your app instead" }));
    expect(screen.getByLabelText("6-digit code")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Use a recovery code instead" }));

    await user.type(screen.getByLabelText("Recovery code"), "ABCDE-12345");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    const notice = await screen.findByText("You used a recovery code. 2 left. Make new ones in My account.");
    expect(notice.closest("[data-sonner-toast]")).toHaveAttribute("data-type", "warning");
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(body).toEqual({ code: "ABCDE-12345", method: "recovery_code" });
  });

  it("shows a wrong code on the field", async () => {
    server.use(
      twoStepRequired(),
      http.post("/auth/login/verify", () => HttpResponse.json({ detail: "That code isn't right." }, { status: 401 })),
    );
    const { user, router } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    const field = await screen.findByLabelText("6-digit code");
    await user.type(field, "000000");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("That code isn't right.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveFocus();
    expect(router.state.location.pathname).toBe("/login");
  });

  it("goes back to the password when the sign-in has timed out", async () => {
    server.use(
      twoStepRequired(),
      http.post("/auth/login/verify", () =>
        HttpResponse.json({ detail: "Too many wrong codes. Enter your password again." }, { status: 410 }),
      ),
    );
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    await user.type(await screen.findByLabelText("6-digit code"), "000000");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many wrong codes. Enter your password again.");
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Work email")).toHaveValue(EMAIL);
    const password = screen.getByLabelText("Password");
    expect(password).toHaveValue("");
    await waitFor(() => expect(password).toHaveFocus());
  });

  it("explains a lockout during the code step", async () => {
    server.use(
      twoStepRequired(),
      http.post("/auth/login/verify", () => HttpResponse.json({ detail: "Locked" }, { status: 429 })),
    );
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    await user.type(await screen.findByLabelText("6-digit code"), "000000");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many sign-in attempts. Wait a minute and try again.");
  });

  it("Back returns to the password step", async () => {
    server.use(twoStepRequired());
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    await user.click(await screen.findByRole("button", { name: "Back" }));
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});

describe("LoginPage: required set-up", () => {
  function mockSetup() {
    const calls = { me: 0, start: 0, confirm: undefined as unknown };
    server.use(
      http.post("/auth/login", () => HttpResponse.json({ status: "two_step_setup_required" })),
      http.post("/auth/login/enrol/start", () => {
        calls.start += 1;
        return HttpResponse.json({
          secret: "JBSWY3DPEHPK3PXP",
          otpauth_uri: "otpauth://totp/Keevah:ada%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=Keevah",
        });
      }),
      http.post("/auth/login/enrol/confirm", async ({ request }) => {
        calls.confirm = await request.json();
        return HttpResponse.json({ status: "signed_in", recovery_codes: RECOVERY_CODES });
      }),
      http.get("/auth/me", () => {
        calls.me += 1;
        return HttpResponse.json(makeMe("admin", { email: EMAIL }));
      }),
    );
    return calls;
  }

  it("sets up two-step sign-in, and signs in only once the recovery codes are saved", async () => {
    const calls = mockSetup();
    const { user, router } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);

    const heading = await screen.findByRole("heading", { level: 1, name: "Set up two-step sign-in" }, { timeout: 3000 });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(
      screen.getByText(
        "The sign-in policy requires two-step sign-in for your role. Set it up now to finish signing in.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText("QR code", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText("Can't scan it? Enter this key instead")).toBeInTheDocument();
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    expect(calls.start).toBe(1);

    await user.type(screen.getByLabelText("6-digit code"), "123456");
    await user.click(screen.getByRole("button", { name: "Turn on two-step sign-in" }));

    // The codes take focus, so a screen reader reads them out first.
    const list = await screen.findByRole("list", { name: "Recovery codes" });
    await waitFor(() => expect(list).toHaveFocus());
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    expect(calls.confirm).toEqual({ code: "123456" });
    // The server has signed in, but the page waits until the codes are saved.
    expect(calls.me).toBe(0);
    expect(sessionFlag.get()).toBe(false);
    expect(router.state.location.pathname).toBe("/login");

    const carryOn = screen.getByRole("button", { name: "Continue" });
    expect(carryOn).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: "I've saved these codes somewhere safe" }));
    await user.click(carryOn);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(calls.me).toBe(1);
    expect(sessionFlag.get()).toBe(true);
  });

  it("shows a wrong first code on the field", async () => {
    mockSetup();
    server.use(
      http.post("/auth/login/enrol/confirm", () => HttpResponse.json({ detail: "That code isn't right." }, { status: 401 })),
    );
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    await screen.findByText("QR code", {}, { timeout: 3000 });
    const field = screen.getByLabelText("6-digit code");
    await user.type(field, "000000");
    await user.click(screen.getByRole("button", { name: "Turn on two-step sign-in" }));
    expect(await screen.findByText("That code isn't right. Check the app and try again.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
  });

  it("goes back to the password when the set-up has timed out", async () => {
    mockSetup();
    server.use(
      http.post("/auth/login/enrol/start", () =>
        HttpResponse.json({ detail: "Your sign-in timed out. Enter your password again." }, { status: 410 }),
      ),
    );
    const { user } = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(user);
    expect(await screen.findByRole("alert", {}, { timeout: 3000 })).toHaveTextContent(
      "Your sign-in timed out. Enter your password again.",
    );
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});

describe("LoginPage: on an organisation's sign-in page", () => {
  const ACME = { short: "acme", look: null, paths: { signIn: "/o/acme", forgot: "/o/acme/forgot-password" } };
  const branded = [
    {
      path: "/o/acme",
      element: (
        <SigninContext value={ACME}>
          <LoginPage />
        </SigninContext>
      ),
    },
    { path: "/o/acme/forgot-password", element: <p>Acme forgot password page</p> },
    ...routes,
  ];
  const signin = () => JSON.parse(localStorage.getItem("ng:brand:last") ?? "null")?.signin;

  it("offers its own 'Forgot password?'", async () => {
    server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: true })));
    const { user, router } = renderRoutes(branded, { path: "/o/acme", me: null });
    const link = await screen.findByRole("link", { name: "Forgot password?" });
    expect(link).toHaveAttribute("href", "/o/acme/forgot-password");
    await user.click(link);
    expect(await screen.findByText("Acme forgot password page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme/forgot-password");
  });

  it("remembers the organisation's link on sign-in, and /login forgets it", async () => {
    server.use(
      http.post("/auth/login", () => signedInResponse()),
      http.get("/auth/me", () => HttpResponse.json(makeMe("admin"))),
    );
    const first = renderRoutes(branded, { path: "/o/acme", me: null });
    await enterPassword(first.user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(signin()).toBe("acme");
    first.unmount();

    const second = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(second.user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(signin()).toBeUndefined();
  });
});
