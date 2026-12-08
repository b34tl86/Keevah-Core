import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { forDarkText, forSidebar, forWhiteText } from "@/lib/brand-color";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { BrandingInput, BrandingSettings } from "./api";
import { BrandingPage } from "./BrandingPage";
import { DEFAULT_EMAIL_COLOR, KEEVAH_LIGHT } from "./preview-tokens";

const settings = (overrides: Partial<BrandingSettings> = {}): BrandingSettings => ({
  allowed: true,
  brand_color: null,
  color_light: null,
  color_dark: null,
  color_sidebar: null,
  email_footer: null,
  logo_light_url: null,
  logo_dark_url: null,
  theme: "keevah",
  accent_color: null,
  sidebar_color: null,
  accent_light: null,
  accent_dark: null,
  font: "fira_sans",
  fonts: [],
  fonts_total_bytes: 0,
  ...overrides,
});

/** The branding routes for organisation 7, with the writes recorded and /auth/me reads counted. */
function mockBranding(initial: BrandingSettings = settings()) {
  let current = initial;
  const seen = { puts: [] as BrandingInput[], uploads: [] as string[], meReads: 0 };
  server.use(
    http.get("/api/tenants/7/branding", () => HttpResponse.json(current)),
    http.put("/api/tenants/7/branding", async ({ request }) => {
      const body = (await request.json()) as BrandingInput;
      seen.puts.push(body);
      current = {
        ...current,
        brand_color: body.brand_color,
        color_light: body.brand_color && forWhiteText(body.brand_color),
        color_dark: body.brand_color && forDarkText(body.brand_color),
        color_sidebar: body.brand_color && forSidebar(body.brand_color),
        email_footer: body.email_footer,
      };
      return HttpResponse.json(current);
    }),
    http.get("/auth/me", () => {
      seen.meReads += 1;
      return HttpResponse.json(makeMe("admin"));
    }),
  );
  return seen;
}

const render = (me = makeMe("admin")) => renderPage(<BrandingPage />, { path: "/settings/branding", me });
const colourField = () => screen.findByRole("textbox", { name: "Brand colour" });

describe("BrandingPage", () => {
  it("shows what the colour is adjusted to when white text would be hard to read", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await colourField(), "#ffd200");
    expect(await screen.findByText(`Adjusted to ${forWhiteText("#ffd200")} so text stays readable`)).toBeInTheDocument();
  });

  it("says nothing about adjusting a colour that is readable as it is", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await colourField(), "#1d3557");
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Brand colour" })).toHaveValue("#1d3557"));
    expect(screen.queryByText(/^Adjusted to/)).not.toBeInTheDocument();
  });

  it("refuses a colour that isn't hex", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await colourField(), "blue");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Enter a colour like #1d4ed8.")).toBeInTheDocument();
    expect(seen.puts).toEqual([]);
  });

  it("saves with a PUT, then re-reads /auth/me so the dashboard wears it", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await colourField(), "#ffd200");
    await user.type(screen.getByRole("textbox", { name: "Footer line" }), "12 High St");
    const before = seen.meReads;
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts).toEqual([{ brand_color: "#ffd200", email_footer: "12 High St" }]);
    await waitFor(() => expect(seen.meReads).toBeGreaterThan(before));
  });

  it("applies nothing before Save", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await colourField(), "#ffd200");
    expect(seen.puts).toEqual([]);
    expect(document.getElementById("org-brand")).toBeNull();
  });

  it("resets to Keevah's colours with a null colour", async () => {
    const seen = mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200", email_footer: "12 High St" }));
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Reset to Keevah's colours" }));
    await waitFor(() => expect(seen.puts).toEqual([{ brand_color: null, email_footer: "12 High St" }]));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Brand colour" })).toHaveValue(""));
  });

  it("shows the server's message when a logo is refused", async () => {
    mockBranding();
    server.use(
      http.put("/api/tenants/7/branding/logo/light", () =>
        HttpResponse.json({ detail: "SVG logos aren't accepted. Use a PNG, JPEG or WebP." }, { status: 422 }),
      ),
    );
    render();
    // Fired directly: the picker's accept list would stop a browser offering it, but "All files" gets round that.
    fireEvent.change(await screen.findByLabelText("Logo"), { target: { files: [new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" })] } });
    expect(await screen.findByText("SVG logos aren't accepted. Use a PNG, JPEG or WebP.")).toBeInTheDocument();
  });

  it("uploads a logo and shows it", async () => {
    mockBranding();
    server.use(
      http.put("/api/tenants/7/branding/logo/light", () => HttpResponse.json(settings({ logo_light_url: "/api/branding/logo/light?tenant_id=7&v=1" }))),
    );
    const { user } = render();
    await user.upload(await screen.findByLabelText("Logo"), new File(["x"], "logo.png", { type: "image/png" }));
    expect(await screen.findByAltText("Current logo")).toHaveAttribute("src", "/api/branding/logo/light?tenant_id=7&v=1");
  });

  it("keeps an unsaved footer and colour when a logo is uploaded", async () => {
    mockBranding();
    server.use(
      http.put("/api/tenants/7/branding/logo/light", () => HttpResponse.json(settings({ logo_light_url: "/api/branding/logo/light?tenant_id=7&v=2" }))),
    );
    const { user } = render();
    await user.type(await colourField(), "#1d3557");
    await user.type(screen.getByRole("textbox", { name: "Footer line" }), "Typed, not saved");
    await user.upload(screen.getByLabelText("Logo"), new File(["x"], "logo.png", { type: "image/png" }));
    await screen.findByAltText("Current logo");
    expect(screen.getByRole("textbox", { name: "Footer line" })).toHaveValue("Typed, not saved");
    expect(screen.getByRole("textbox", { name: "Brand colour" })).toHaveValue("#1d3557");
  });

  it("keeps an unsaved footer when the colour is reset", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200" }));
    const { user } = render();
    await user.type(await screen.findByRole("textbox", { name: "Footer line" }), "Typed, not saved");
    await user.click(screen.getByRole("button", { name: "Reset to Keevah's colours" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Brand colour" })).toHaveValue(""));
    expect(screen.getByRole("textbox", { name: "Footer line" })).toHaveValue("Typed, not saved");
  });

  it("shows the light colour with white text on the email header in the dark panel too", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200" }));
    render();
    const dark = await screen.findByRole("group", { name: "Dark preview" });
    const header = within(dark).getByText("Email header").parentElement!;
    expect(header).toHaveStyle({ backgroundColor: forWhiteText("#ffd200"), color: "#ffffff" });
  });

  it("shows the reason and no form when branding isn't allowed", async () => {
    mockBranding(settings({ allowed: false }));
    render();
    expect(await screen.findByText("A super admin needs to allow branding for this organisation.")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Brand colour" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("previews the top bar, sidebar, button and email header in light and dark", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200", email_footer: "12 High St" }));
    render();
    for (const name of ["Light preview", "Dark preview"]) {
      const preview = await screen.findByRole("group", { name });
      for (const part of ["Top bar", "Sidebar", "Button", "Email header", "12 High St"]) {
        expect(within(preview).getByText(part)).toBeInTheDocument();
      }
    }
    expect(screen.getByRole("group", { name: "Light preview" })).toHaveStyle({ "--primary": forWhiteText("#ffd200") });
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveStyle({ "--primary": forDarkText("#ffd200") });
  });
});

describe("BrandingPage preview, final review", () => {
  afterEach(() => {
    document.getElementById("org-brand")?.remove();
    document.documentElement.classList.remove("dark");
  });

  it("keeps the light panel light for a viewer in dark mode", async () => {
    document.documentElement.classList.add("dark");
    mockBranding();
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    expect(light).toHaveStyle({ "--background": KEEVAH_LIGHT["--background"], "--card": "#ffffff", "--sidebar": "#262b33", colorScheme: "light" });
    expect(light).not.toHaveClass("dark");
  });

  it("previews Keevah's colours for a blank field, not the brand live on the page", async () => {
    // The saved brand is live on the page, and the person clears the field to see what Reset would do.
    const style = document.createElement("style");
    style.id = "org-brand";
    style.textContent = ":root:not(.dark){--primary:#846b00;--sidebar:#695500}";
    document.head.appendChild(style);
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#846b00", color_dark: "#ffd200" }));
    const { user } = render();
    await user.clear(await colourField());
    const light = screen.getByRole("group", { name: "Light preview" });
    expect(light).toHaveStyle({ "--primary": "#262b33", "--sidebar": "#262b33" });
    const header = within(light).getByText("Email header").parentElement!;
    expect(header).toHaveStyle({ backgroundColor: DEFAULT_EMAIL_COLOR });
  });

  it("previews the sidebar in its own darker colour", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#846b00", color_dark: "#ffd200" }));
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    expect(light).toHaveStyle({ "--primary": forWhiteText("#ffd200"), "--sidebar": forSidebar("#ffd200") });
    expect(screen.getByText(`Sidebar: adjusted to ${forSidebar("#ffd200")} so its text stays readable`)).toBeInTheDocument();
  });

  it("shows the dark-background logo on the sidebar and email header, else the light logo on a plate", async () => {
    mockBranding(settings({ logo_light_url: "/l.png", logo_dark_url: null }));
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    const marks = within(light).getAllByTestId("dark-surface-logo");
    expect(marks).toHaveLength(2); // sidebar and email header
    for (const m of marks) {
      expect(m).toHaveAttribute("src", "/l.png");
      expect(m).toHaveClass("bg-white");
    }
  });

  it("uses the dark-background logo on dark surfaces when there is one", async () => {
    mockBranding(settings({ logo_light_url: "/l.png", logo_dark_url: "/d.png" }));
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    for (const m of within(light).getAllByTestId("dark-surface-logo")) {
      expect(m).toHaveAttribute("src", "/d.png");
      expect(m).not.toHaveClass("bg-white");
    }
  });
});

describe("preview tokens", () => {
  it("match Keevah's light tokens in index.css", () => {
    const css = readFileSync(resolve(__dirname, "../../index.css"), "utf8");
    const root = css.slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {")));
    for (const [name, value] of Object.entries(KEEVAH_LIGHT)) expect(root, name).toContain(`${name}: ${value};`);
  });
});
