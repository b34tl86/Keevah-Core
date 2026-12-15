import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { ACTIVE_ORG_KEY } from "@/auth/active-org";
import { routes as appRoutes } from "@/router";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { FONT_SHEETS } from "@/theme/fonts";
import type { Branding, Me } from "@/types/api";
import { cleanLook, rememberSignin } from "./signin-look";

// The QR library is its own lazy chunk; a stand-in keeps the tests about the flow.
vi.mock("@/components/common/QrCode", () => ({ default: () => <div>QR code</div> }));

// The sign-in routes exactly as the app has them, with stand-ins for the pages behind sign-in.
const SIGNIN = new Set(["/login", "/forgot-password", "/set-password", "/o/:short"]);
const routes: RouteObject[] = [
  ...appRoutes.filter((r) => SIGNIN.has(r.path ?? "")),
  { path: "/", element: <p>Overview page</p> },
  { path: "/calls", element: <p>Calls page</p> },
  // The app's own catch-all, inside RequireAuth.
  { path: "*", element: <p>Not found page</p> },
];

const KEY = "ng:brand:last";
const LOGO = "/o/acme/logo/light.0123456789abcdef.png";
const DARK_LOGO = "/o/acme/logo/dark.fedcba9876543210.png";
const WELCOME = "Welcome to Acme's reception dashboard";
const TAGLINE = "Every client's phone line, on one board.";
const ALT = "Organisation logo";
const BRANDED = { branded: true, welcome: WELCOME, logo_light_url: LOGO, logo_dark_url: null, font: "inter" };
const PLAIN = { branded: false, welcome: null, logo_light_url: null, logo_dark_url: null, font: null };
const BRANDING: Branding = {
  color_light: "#1a3d7c",
  color_dark: null,
  color_sidebar: null,
  logo_light_url: null,
  logo_dark_url: null,
  theme: "keevah",
  accent_light: null,
  accent_dark: null,
  font: "fira_sans",
  font_faces: [],
};

type User = ReturnType<typeof renderRoutes>["user"];

/** Answers look.json with `body`; returns the paths asked for. */
function mockLook(body: Record<string, unknown> = BRANDED) {
  const asked: string[] = [];
  server.use(
    http.get("/o/:short/look.json", ({ request }) => {
      asked.push(new URL(request.url).pathname);
      return HttpResponse.json(body);
    }),
  );
  return asked;
}

function mockSignIn(me: Me = makeMe("admin")) {
  server.use(
    http.post("/auth/login", () => HttpResponse.json({ status: "signed_in", redirect: "/" })),
    http.get("/auth/me", () => HttpResponse.json(me)),
  );
}

async function enterPassword(user: User) {
  await user.type(await screen.findByLabelText("Work email", {}, { timeout: 3000 }), "ada@example.com");
  await user.type(screen.getByLabelText("Password"), "Correct-Horse-1!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

const signinLinks = () => [...document.head.querySelectorAll<HTMLLinkElement>("link[data-org-signin]")];
const findHeading = (name: string) => screen.findByRole("heading", { level: 1, name }, { timeout: 3000 });
const brandCache = () => JSON.parse(localStorage.getItem(KEY) ?? "null");

function addLink(href: string) {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.setAttribute("href", href);
  link.setAttribute("data-org-signin", "");
  document.head.appendChild(link);
  return link;
}

beforeEach(() => {
  server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: true })));
});

afterEach(() => {
  for (const el of document.head.querySelectorAll("link[data-org-signin],link[data-font-preview],link[data-org-font],#org-brand"))
    el.remove();
});

describe("the branded sign-in page", () => {
  it("wears the organisation's logo, welcome line, stylesheet and typeface, and its own links", async () => {
    mockLook();
    const { container } = renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    const welcome = screen.getAllByText(WELCOME);
    expect(welcome.length).toBeGreaterThan(0);
    for (const line of welcome) expect(line).toHaveAttribute("dir", "auto");
    const logos = screen.getAllByAltText(ALT);
    expect(logos.length).toBeGreaterThan(0);
    for (const img of logos) expect(img).toHaveAttribute("src", LOGO);
    expect(container).not.toHaveTextContent(TAGLINE);
    // "Sign in" and "Keevah administration" stay.
    expect(screen.getByText("Keevah administration")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/o/acme/forgot-password");
    expect(signinLinks()).toHaveLength(1);
    expect(signinLinks()[0]).toHaveAttribute("href", "/o/acme/theme.css");
    await waitFor(() =>
      expect(document.head.querySelector(`link[data-font-preview][href="${FONT_SHEETS.inter[0]}"]`)).not.toBeNull(),
    );
  });

  it("reuses the server's stylesheet link and drops any other", async () => {
    const served = addLink("/o/acme/theme.css");
    const stale = addLink("/o/old/theme.css");
    mockLook();
    renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(signinLinks()).toEqual([served]);
    expect(stale.isConnected).toBe(false);
  });

  it("shows the Keevah spinner until the look arrives", async () => {
    let answer!: () => void;
    const ready = new Promise<void>((resolve) => (answer = resolve));
    server.use(
      http.get("/o/:short/look.json", async () => {
        await ready;
        return HttpResponse.json(BRANDED);
      }),
    );
    renderRoutes(routes, { path: "/o/acme", me: null });
    expect((await screen.findAllByRole("status", { name: "Loading" }, { timeout: 3000 })).length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
    answer();
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(screen.getAllByAltText(ALT).length).toBeGreaterThan(0);
  });

  it("an unknown name shows the plain page, word for word", async () => {
    const asked = mockLook(PLAIN);
    const plain = renderRoutes(routes, { path: "/login", me: null });
    await screen.findByRole("link", { name: "Forgot password?" }, { timeout: 3000 });
    const text = plain.container.textContent;
    plain.unmount();

    const unknown = renderRoutes(routes, { path: "/o/nobody", me: null });
    await screen.findByRole("link", { name: "Forgot password?" }, { timeout: 3000 });
    expect(unknown.container.textContent).toBe(text);
    expect(text).toContain(TAGLINE);
    expect(screen.queryByAltText(ALT)).not.toBeInTheDocument();
    expect(asked).toEqual(["/o/nobody/look.json"]);
  });

  it("a failed look shows the plain page", async () => {
    server.use(http.get("/o/:short/look.json", () => HttpResponse.json({ detail: "x" }, { status: 500 })));
    renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(screen.getByText(TAGLINE)).toBeInTheDocument();
    expect(screen.queryByAltText(ALT)).not.toBeInTheDocument();
  });

  it("a name that can't be a short name goes to /login, keeping ?next", async () => {
    const asked = mockLook();
    const { router } = renderRoutes(routes, { path: "/o/Bad_Name!?next=%2Fcalls", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe("?next=%2Fcalls");
    expect(asked).toEqual([]);
    expect(signinLinks()).toHaveLength(0);
  });

  it("a link in capitals with a trailing slash is the same page", async () => {
    const asked = mockLook();
    renderRoutes(routes, { path: "/O/ACME/", me: null });
    expect(await screen.findByRole("link", { name: "Forgot password?" }, { timeout: 3000 })).toHaveAttribute(
      "href",
      "/o/acme/forgot-password",
    );
    expect(asked).toEqual(["/o/acme/look.json"]);
    expect(signinLinks().map((l) => l.getAttribute("href"))).toEqual(["/o/acme/theme.css"]);
  });

  it("a welcome line without a logo keeps the Keevah mark; a logo without one drops the tagline", async () => {
    mockLook({ ...BRANDED, logo_light_url: null });
    const first = renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(screen.getAllByText(WELCOME).length).toBeGreaterThan(0);
    expect(screen.getByText("AI Receptionist")).toBeInTheDocument();
    expect(screen.queryByAltText(ALT)).not.toBeInTheDocument();
    expect(first.container).not.toHaveTextContent(TAGLINE);
    first.unmount();

    mockLook({ ...BRANDED, welcome: null });
    const second = renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(screen.getAllByAltText(ALT).length).toBeGreaterThan(0);
    expect(second.container).not.toHaveTextContent(TAGLINE);
    expect(second.container).not.toHaveTextContent("AI Receptionist");
  });

  it("the dark sign panel takes the dark-background logo", async () => {
    mockLook({ ...BRANDED, logo_dark_url: DARK_LOGO });
    const { container } = renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    const panel = container.querySelectorAll("aside img");
    expect(panel).toHaveLength(1);
    expect(panel[0]).toHaveAttribute("src", DARK_LOGO);
    expect(panel[0]).toHaveAttribute("alt", ALT);
  });

  it("ignores logo addresses and typefaces that aren't the server's", async () => {
    mockLook({
      ...BRANDED,
      logo_light_url: "https://evil/x.png",
      logo_dark_url: "/o/other/logo/dark.0123456789abcdef.png",
      font: "x",
    });
    renderRoutes(routes, { path: "/o/acme", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(screen.getAllByText(WELCOME).length).toBeGreaterThan(0);
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(document.head.querySelector("link[data-font-preview]")).toBeNull();
  });
});

describe("signing in at the branded page", () => {
  /** Signs in at `path` from a browser last used for organisation 9; what the sign-in did to storage and requests. */
  async function signInAt(path: string) {
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem(ACTIVE_ORG_KEY, "9");
    mockLook();
    mockSignIn();
    const requests: string[] = [];
    const record = ({ request }: { request: Request }) => {
      const url = new URL(request.url);
      requests.push(url.pathname + url.search);
    };
    server.events.on("request:start", record);
    const { user, router, unmount } = renderRoutes(routes, { path, me: null });
    await enterPassword(user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    server.events.removeListener("request:start", record);
    const result = {
      pathname: router.state.location.pathname,
      activeOrg: localStorage.getItem(ACTIVE_ORG_KEY),
      tabOrg: sessionStorage.getItem(ACTIVE_ORG_KEY),
      requests,
      cache: brandCache(),
      links: signinLinks().length,
    };
    unmount();
    return result;
  }

  it("lands where /login would, remembers the link, and takes the stylesheet away", async () => {
    const plain = await signInAt("/login");
    const branded = await signInAt("/o/acme");
    expect(branded.pathname).toBe("/");
    expect(branded.cache).toEqual({ v: 2, tenantId: null, look: null, signin: "acme" });
    expect(branded.links).toBe(0);
    // The organisation the person lands in, and what each request names, are exactly as at /login.
    expect(branded.activeOrg).toBe(plain.activeOrg);
    expect(branded.tabOrg).toBe(plain.tabOrg);
    expect(branded.requests.filter((r) => !r.startsWith("/o/"))).toEqual(plain.requests);
    expect(branded.requests.filter((r) => r.startsWith("/o/"))).toEqual(["/o/acme/look.json"]);
    expect(plain.cache).toBeNull();
  });

  it("remembers the name in lower case from a link in capitals", async () => {
    mockLook();
    mockSignIn();
    const { user } = renderRoutes(routes, { path: "/O/ACME/", me: null });
    await enterPassword(user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(brandCache()?.signin).toBe("acme");
  });

  it("a sign-in at /login afterwards forgets the link and keeps the organisation's look", async () => {
    const me = makeMe("admin");
    me.active!.branding = BRANDING;
    mockLook();
    mockSignIn(me);
    const first = renderRoutes(routes, { path: "/o/acme", me: null });
    await enterPassword(first.user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(brandCache()).toMatchObject({ v: 2, tenantId: 7, signin: "acme" });
    first.unmount();

    const second = renderRoutes(routes, { path: "/login", me: null });
    await enterPassword(second.user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    const cache = brandCache();
    expect(cache).toMatchObject({ v: 2, tenantId: 7 });
    expect(cache.look).not.toBeNull();
    // applyBranding writes the link it finds: none now.
    expect(cache.signin ?? null).toBeNull();
  });

  it("after an expired session, goes back to the page the person was on", async () => {
    mockLook();
    mockSignIn();
    const { user, router } = renderRoutes(routes, { path: "/o/acme?next=%2Fcalls", me: null });
    expect(await screen.findByText("Sign in to continue where you left off.", {}, { timeout: 3000 })).toBeInTheDocument();
    await enterPassword(user);
    expect(await screen.findByText("Calls page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/calls");
  });

  it("a ?next that is itself a sign-in page lands on /", async () => {
    mockLook();
    mockSignIn();
    const { user, router } = renderRoutes(routes, { path: "/o/acme?next=%2Fo%2Facme", me: null });
    await enterPassword(user);
    expect(await screen.findByText("Overview page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("keeps the logo on the two-step code step", async () => {
    mockLook();
    server.use(http.post("/auth/login", () => HttpResponse.json({ status: "two_step_required", methods: ["totp"] })));
    const { user } = renderRoutes(routes, { path: "/o/acme", me: null });
    await enterPassword(user);
    expect(await findHeading("Enter your code")).toBeInTheDocument();
    expect(screen.getAllByAltText(ALT)[0]).toHaveAttribute("src", LOGO);
    expect(screen.getAllByText(WELCOME).length).toBeGreaterThan(0);
  });
});

describe("the branded page's other pages", () => {
  it("forgot password keeps the look and goes back to the branded page", async () => {
    mockLook();
    const { user, router } = renderRoutes(routes, { path: "/o/acme/forgot-password", me: null });
    expect(await findHeading("Reset your password")).toBeInTheDocument();
    expect(screen.getAllByAltText(ALT).length).toBeGreaterThan(0);
    const back = screen.getByRole("link", { name: "Back to sign in" });
    expect(back).toHaveAttribute("href", "/o/acme");
    await user.click(back);
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme");
  });

  it("set-password without a token sends people to the branded page", async () => {
    mockLook();
    renderRoutes(routes, { path: "/o/acme/set-password", me: null });
    expect(await screen.findByRole("link", { name: "Go to sign in" }, { timeout: 3000 })).toHaveAttribute("href", "/o/acme");
    expect(screen.getAllByAltText(ALT).length).toBeGreaterThan(0);
  });
});

describe("cleanLook", () => {
  it("keeps what the server sends", () => {
    expect(cleanLook(BRANDED, "acme")).toEqual(BRANDED);
    expect(cleanLook({ ...BRANDED, logo_dark_url: DARK_LOGO }, "acme").logo_dark_url).toBe(DARK_LOGO);
  });

  it.each([null, "x", 42, [], {}, { branded: "yes", welcome: WELCOME }])("reads %j as plain", (raw) => {
    expect(cleanLook(raw, "acme")).toEqual(PLAIN);
  });

  it.each([
    "https://evil/x.png",
    "//evil/o/acme/logo/light.0123456789abcdef.png",
    "/o/other/logo/light.0123456789abcdef.png",
    "/o/acme/logo/light.0123456789ABCDEF.png",
    "/o/acme/logo/light.0123456789abcdef.svg",
    "/o/acme/logo/light.0123456789abcdef.png?x",
    "/o/acme/logo/other.0123456789abcdef.png",
    "javascript:alert(1)",
    42,
  ])("drops the logo %j", (url) => {
    expect(cleanLook({ ...BRANDED, logo_light_url: url, logo_dark_url: url }, "acme")).toMatchObject({
      logo_light_url: null,
      logo_dark_url: null,
    });
  });

  it("takes only a bundled typeface", () => {
    for (const font of Object.keys(FONT_SHEETS)) expect(cleanLook({ ...BRANDED, font }, "acme").font).toBe(font);
    for (const font of ["x", "fira_sans", "uploaded", "constructor", "__proto__", 1])
      expect(cleanLook({ ...BRANDED, font }, "acme").font).toBeNull();
  });

  it("takes a welcome line of up to 120 characters, counting an emoji as one", () => {
    const longest = "a".repeat(120);
    expect(cleanLook({ ...BRANDED, welcome: longest }, "acme").welcome).toBe(longest);
    expect(cleanLook({ ...BRANDED, welcome: "a".repeat(121) }, "acme").welcome).toBeNull();
    const emoji = `${"a".repeat(118)} 👋`;
    expect(cleanLook({ ...BRANDED, welcome: emoji }, "acme").welcome).toBe(emoji);
    expect(cleanLook({ ...BRANDED, welcome: 7 }, "acme").welcome).toBeNull();
    expect(cleanLook({ ...BRANDED, welcome: "" }, "acme").welcome).toBeNull();
  });
});

describe("rememberSignin", () => {
  const look = { light: { primary: "#1a3d7c" }, dark: {}, font: null };

  it("starts the cache when there is none", () => {
    rememberSignin("acme");
    expect(brandCache()).toEqual({ v: 2, tenantId: null, look: null, signin: "acme" });
  });

  it("adds the link to the organisation's cached look, and replaces an older link", () => {
    localStorage.setItem(KEY, JSON.stringify({ v: 2, tenantId: 7, look, signin: "old" }));
    rememberSignin("acme");
    expect(brandCache()).toEqual({ v: 2, tenantId: 7, look, signin: "acme" });
  });

  it("starts again from a broken cache", () => {
    localStorage.setItem(KEY, "{nope");
    rememberSignin("acme");
    expect(brandCache()).toEqual({ v: 2, tenantId: null, look: null, signin: "acme" });
  });

  it("null drops the link and keeps the look", () => {
    localStorage.setItem(KEY, JSON.stringify({ v: 2, tenantId: 7, look, signin: "acme" }));
    rememberSignin(null);
    expect(brandCache()).toEqual({ v: 2, tenantId: 7, look });
  });

  it("null removes the cache when it holds only the link", () => {
    localStorage.setItem(KEY, JSON.stringify({ v: 2, tenantId: null, look: null, signin: "acme" }));
    rememberSignin(null);
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("never stores a name that isn't a short name", () => {
    rememberSignin("//evil.com");
    expect(localStorage.getItem(KEY)).toBeNull();
  });
});

describe("any other path under /o/<short name>", () => {
  // The server links the stylesheet for every page path under /o/<short>, so each of them must end on a sign-in page,
  // which removes it on the way out.
  it("lands on the branded sign-in page, keeping ?next, and leaves no stylesheet after signing in", async () => {
    const served = addLink("/o/acme/theme.css");
    mockLook();
    mockSignIn();
    const { user, router } = renderRoutes(routes, { path: "/o/acme/login?next=%2Fcalls", me: null });
    expect(await findHeading("Sign in")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme");
    expect(router.state.location.search).toBe("?next=%2Fcalls");
    expect(screen.getAllByAltText(ALT).length).toBeGreaterThan(0);
    expect(signinLinks()).toEqual([served]);
    await enterPassword(user);
    expect(await screen.findByText("Calls page")).toBeInTheDocument();
    expect(signinLinks()).toHaveLength(0);
  });

  it("a signed-in visit goes on into the app without the stylesheet", async () => {
    addLink("/o/acme/theme.css");
    mockLook();
    const { router } = renderRoutes(routes, { path: "/O/ACME/whatever/else", me: makeMe("admin") });
    expect(await screen.findByText("Overview page", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    expect(signinLinks()).toHaveLength(0);
  });
});
