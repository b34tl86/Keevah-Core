import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { accentLight, forDarkText, forSidebar, forWhiteText } from "@/lib/brand-color";
import { THEME_KEYS, THEMES } from "@/theme/themes";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { BrandingPage } from "./BrandingPage";
import { DEFAULT_EMAIL_COLOR } from "./preview-tokens";
import { mockBranding, settings } from "./test-utils";

const render = (me = makeMe("admin")) => renderPage(<BrandingPage />, { path: "/settings/branding", me });
const brandField = () => screen.findByRole("textbox", { name: "Brand" });
const note = (text: string) => screen.findByText(text);

afterEach(() => {
  document.getElementById("org-brand")?.remove();
  document.documentElement.classList.remove("dark");
});

describe("BrandingPage", () => {
  it("shows what the colour is adjusted to when white text would be hard to read", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#ffd200");
    expect(await note(`Darkened to ${forWhiteText("#ffd200")} so text on it stays readable.`)).toBeInTheDocument();
  });

  it("says nothing about adjusting a colour that is readable as it is", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#1d3557");
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("#1d3557"));
    expect(screen.queryByText(/^Darkened to/)).not.toBeInTheDocument();
  });

  it("refuses a colour that isn't hex", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await brandField(), "blue");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Enter a colour like #1d4ed8.")).toBeInTheDocument();
    expect(seen.puts).toEqual([]);
  });

  it("saves with a PUT, then re-reads /auth/me so the dashboard wears it", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#ffd200");
    await user.type(screen.getByRole("textbox", { name: "Footer line" }), "12 High St");
    const before = seen.meReads;
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts).toEqual([
      { brand_color: "#ffd200", email_footer: "12 High St", theme: "keevah", accent_color: null, sidebar_color: null, font: "fira_sans", signin_welcome: null },
    ]);
    await waitFor(() => expect(seen.meReads).toBeGreaterThan(before));
  });

  it("sends the theme, accent, sidebar and typeface with the colour and footer", async () => {
    const seen = mockBranding(settings({ email_footer: "12 High St" }));
    const { user } = render();
    await user.click(await screen.findByRole("radio", { name: "Sand" }));
    await user.type(screen.getByRole("textbox", { name: "Accent" }), "#1a3d7c");
    await user.type(screen.getByRole("textbox", { name: "Sidebar" }), "#123");
    await user.click(screen.getByRole("radio", { name: "Inter" }));
    const before = seen.meReads;
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts).toEqual([
      { brand_color: null, email_footer: "12 High St", theme: "sand", accent_color: "#1a3d7c", sidebar_color: "#112233", font: "inter", signin_welcome: null },
    ]);
    await waitFor(() => expect(seen.meReads).toBeGreaterThan(before));
    // Saved: the form is clean again, on the saved values.
    expect(screen.getByRole("radio", { name: "Sand" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("applies nothing before Save", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#ffd200");
    await user.click(screen.getByRole("radio", { name: "Emerald" }));
    expect(seen.puts).toEqual([]);
    expect(document.getElementById("org-brand")).toBeNull();
  });

  it("goes back to the theme's colours, clearing Brand, Accent and Sidebar and keeping the rest", async () => {
    const seen = mockBranding(
      settings({ brand_color: "#ffd200", accent_color: "#1a3d7c", sidebar_color: "#123456", email_footer: "12 High St", theme: "sand", font: "inter" }),
    );
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Use the theme's colours" }));
    await waitFor(() =>
      expect(seen.puts).toEqual([{ brand_color: null, email_footer: "12 High St", accent_color: null, sidebar_color: null }]),
    );
    for (const name of ["Brand", "Accent", "Sidebar"]) {
      await waitFor(() => expect(screen.getByRole("textbox", { name })).toHaveValue(""));
    }
    expect(screen.getByRole("radio", { name: "Sand" })).toBeChecked();
  });

  it("offers no reset without a colour of its own", async () => {
    mockBranding(settings({ theme: "sand" }));
    render();
    await brandField();
    expect(screen.queryByRole("button", { name: "Use the theme's colours" })).not.toBeInTheDocument();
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

  it("keeps an unsaved footer, colour and theme when a logo is uploaded", async () => {
    mockBranding();
    server.use(
      http.put("/api/tenants/7/branding/logo/light", () => HttpResponse.json(settings({ logo_light_url: "/api/branding/logo/light?tenant_id=7&v=2" }))),
    );
    const { user } = render();
    await user.type(await brandField(), "#1d3557");
    await user.click(screen.getByRole("radio", { name: "Slate" }));
    await user.type(screen.getByRole("textbox", { name: "Footer line" }), "Typed, not saved");
    await user.upload(screen.getByLabelText("Logo"), new File(["x"], "logo.png", { type: "image/png" }));
    await screen.findByAltText("Current logo");
    expect(screen.getByRole("textbox", { name: "Footer line" })).toHaveValue("Typed, not saved");
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("#1d3557");
    expect(screen.getByRole("radio", { name: "Slate" })).toBeChecked();
  });

  it("keeps an unsaved footer when the colours are reset", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200" }));
    const { user } = render();
    await user.type(await screen.findByRole("textbox", { name: "Footer line" }), "Typed, not saved");
    await user.click(screen.getByRole("button", { name: "Use the theme's colours" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue(""));
    expect(screen.getByRole("textbox", { name: "Footer line" })).toHaveValue("Typed, not saved");
  });

  it("shows the light colour with white text on the email header in the dark panel too", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200" }));
    const { user } = render();
    await user.click(await screen.findByRole("radio", { name: "Dark" }));
    const dark = screen.getByRole("group", { name: "Dark preview" });
    const header = within(dark).getByText("Email header").parentElement!;
    expect(header).toHaveStyle({ backgroundColor: forWhiteText("#ffd200"), color: "#ffffff" });
  });

  it("shows the reason and no form when branding isn't allowed", async () => {
    mockBranding(settings({ allowed: false }));
    render();
    expect(await screen.findByText("A super admin needs to allow branding for this organisation.")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Keevah" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Inter" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload a font" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("previews the top bar, sidebar, button and email header in light and dark", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#7a6400", color_dark: "#ffd200", email_footer: "12 High St" }));
    const { user } = render();
    for (const [mode, name] of [["Light", "Light preview"], ["Dark", "Dark preview"]] as const) {
      await user.click(await screen.findByRole("radio", { name: mode }));
      const preview = screen.getByRole("group", { name });
      for (const part of ["Top bar", "Sidebar", "Button", "Email header", "12 High St"]) {
        expect(within(preview).getByText(part)).toBeInTheDocument();
      }
    }
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveStyle({ "--primary": forDarkText("#ffd200") });
    await user.click(screen.getByRole("radio", { name: "Light" }));
    expect(screen.getByRole("group", { name: "Light preview" })).toHaveStyle({ "--primary": forWhiteText("#ffd200") });
  });
});

describe("the theme picker", () => {
  it("shows the six themes as radios named by their labels, each with a light and a dark chip, the saved one checked", async () => {
    mockBranding(settings({ theme: "emerald" }));
    render();
    const group = await screen.findByRole("radiogroup", { name: "Theme" });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((r) => r.getAttribute("value"))).toEqual(THEME_KEYS);
    for (const key of THEME_KEYS) {
      const radio = within(group).getByRole("radio", { name: THEMES[key].label });
      const swatch = radio.closest("label")!;
      expect(swatch.querySelector('[data-chip="light"]')).toHaveStyle({ backgroundColor: THEMES[key].light.background });
      expect(swatch.querySelector('[data-chip="dark"]')).toHaveStyle({ backgroundColor: THEMES[key].dark.background });
      expect(radio).toHaveProperty("checked", key === "emerald");
    }
    // The saved one says so in words, not only by its border.
    expect(within(group).getByRole("radio", { name: "Emerald" })).toHaveAccessibleDescription("In use");
  });

  it("shows a chosen theme in the preview at once, in light and dark, and sends nothing until Save", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.click(await screen.findByRole("radio", { name: "Sand" }));
    expect(screen.getByRole("group", { name: "Light preview" })).toHaveStyle({
      "--background": THEMES.sand.light.background,
      "--sidebar": THEMES.sand.light.sidebar,
    });
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveStyle({ "--background": THEMES.sand.dark.background });
    expect(seen.puts).toEqual([]);
    expect(document.getElementById("org-brand")).toBeNull();
  });

  it("heads the email preview in a theme's own primary when there's no brand colour", async () => {
    mockBranding();
    const { user } = render();
    const header = () => within(screen.getByRole("group", { name: "Light preview" })).getByText("Email header").parentElement!;
    await waitFor(() => expect(header()).toHaveStyle({ backgroundColor: DEFAULT_EMAIL_COLOR }));
    await user.click(screen.getByRole("radio", { name: "Emerald" }));
    expect(header()).toHaveStyle({ backgroundColor: THEMES.emerald.light.primary });
  });
});

describe("the colours on a theme", () => {
  it("keeps 7:1 on High Contrast, and says what it changed", async () => {
    mockBranding(settings({ theme: "high_contrast" }));
    const { user } = render();
    const brand = await brandField();
    await user.type(brand, "#3a6ea5");
    // Readable at 4.5:1 on Keevah, but High Contrast asks 7:1.
    expect(forWhiteText("#3a6ea5")).toBe("#3a6ea5");
    await waitFor(() => expect(brand).toHaveAccessibleDescription(expect.stringContaining(`Darkened to ${forWhiteText("#3a6ea5", "high_contrast")} so text on it stays readable.`)));
    await user.clear(brand);
    await user.type(brand, "#1a3d7c");
    // Already 7:1 under white, so the light colour is kept; dark mode lightens it under black text.
    expect(forWhiteText("#1a3d7c", "high_contrast")).toBe("#1a3d7c");
    await waitFor(() =>
      expect(brand).toHaveAccessibleDescription(
        expect.stringContaining(`In dark mode: lightened to ${forDarkText("#1a3d7c", "high_contrast")} so text on it stays readable.`),
      ),
    );
    expect(brand).not.toHaveAccessibleDescription(expect.stringContaining("Darkened"));
    const accent = screen.getByRole("textbox", { name: "Accent" });
    await user.type(accent, "#1a3d7c");
    await waitFor(() =>
      expect(accent).toHaveAccessibleDescription(expect.stringContaining(`Lightened to ${accentLight("#1a3d7c", "high_contrast")} so text on it stays readable.`)),
    );
  });

  it("works the notes out again when the theme changes", async () => {
    mockBranding();
    const { user } = render();
    const brand = await brandField();
    await user.type(brand, "#3a6ea5");
    await waitFor(() => expect(brand).toHaveValue("#3a6ea5"));
    expect(brand).not.toHaveAccessibleDescription(expect.stringContaining("Darkened"));
    await user.click(screen.getByRole("radio", { name: "High Contrast" }));
    await waitFor(() =>
      expect(brand).toHaveAccessibleDescription(expect.stringContaining(`Darkened to ${forWhiteText("#3a6ea5", "high_contrast")} so text on it stays readable.`)),
    );
  });

  it("previews High Contrast's dark buttons with black text", async () => {
    mockBranding(settings({ theme: "high_contrast" }));
    const { user } = render();
    await user.type(await brandField(), "#1a3d7c");
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveStyle({
      "--primary": forDarkText("#1a3d7c", "high_contrast"),
      "--primary-foreground": "#000000",
    });
  });

  it("previews the accent on highlights in both modes", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await screen.findByRole("textbox", { name: "Accent" }), "#1a3d7c");
    await waitFor(() => expect(screen.getByRole("group", { name: "Light preview" })).toHaveStyle({ "--accent": accentLight("#1a3d7c") }));
  });

  it("follows Brand on a blank Sidebar in light mode, and takes the Sidebar colour when there is one", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#ffd200");
    const light = screen.getByRole("group", { name: "Light preview" });
    await waitFor(() => expect(light).toHaveStyle({ "--sidebar": forSidebar("#ffd200") }));
    expect(screen.getByText("Follows Brand in light mode.")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Sidebar" }), "#2e7d32");
    await waitFor(() => expect(light).toHaveStyle({ "--sidebar": forSidebar("#2e7d32") }));
    expect(screen.queryByText("Follows Brand in light mode.")).not.toBeInTheDocument();
  });

  it("says each colour field is optional", async () => {
    mockBranding();
    render();
    for (const name of ["Brand", "Accent", "Sidebar"]) {
      expect(await screen.findByRole("textbox", { name })).toHaveAccessibleDescription(expect.stringContaining("Leave blank to use the theme's own."));
    }
  });
});

describe("the preview", () => {
  it("switches between light and dark, and desktop and phone, with 44 px targets on phones", async () => {
    mockBranding();
    const { user } = render();
    for (const name of ["Light", "Dark", "Desktop", "Phone"]) {
      expect((await screen.findByRole("radio", { name })).closest("label")).toHaveClass("min-h-11");
    }
    expect(screen.getByRole("radio", { name: "Light" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Desktop" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "Phone" }));
    const phone = screen.getByRole("group", { name: "Light preview" });
    expect(phone).toHaveAttribute("data-screen", "phone");
    expect(within(phone).getByText("Messages")).toBeInTheDocument();
    expect(within(phone).queryByText("Sidebar")).not.toBeInTheDocument();
  });

  it("keeps the light panel light for a viewer in dark mode", async () => {
    document.documentElement.classList.add("dark");
    mockBranding();
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    expect(light).toHaveStyle({
      "--background": THEMES.keevah.light.background,
      "--card": "#ffffff",
      "--sidebar": THEMES.keevah.light.sidebar,
      colorScheme: "light",
    });
    expect(light).not.toHaveClass("dark");
  });

  it("previews the theme's colours for a blank field, not the brand live on the page", async () => {
    // The saved brand is live on the page, and the person clears the field to see what the reset would do.
    const style = document.createElement("style");
    style.id = "org-brand";
    style.textContent = ":root:not(.dark){--primary:#846b00;--sidebar:#695500}";
    document.head.appendChild(style);
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#846b00", color_dark: "#ffd200" }));
    const { user } = render();
    await user.clear(await brandField());
    const light = screen.getByRole("group", { name: "Light preview" });
    expect(light).toHaveStyle({ "--primary": THEMES.keevah.light.primary, "--sidebar": THEMES.keevah.light.sidebar });
    const header = within(light).getByText("Email header").parentElement!;
    expect(header).toHaveStyle({ backgroundColor: DEFAULT_EMAIL_COLOR });
  });

  it("previews the sidebar in its own darker colour, and says so", async () => {
    mockBranding(settings({ brand_color: "#ffd200", color_light: "#846b00", color_dark: "#ffd200" }));
    render();
    const light = await screen.findByRole("group", { name: "Light preview" });
    await waitFor(() => expect(light).toHaveStyle({ "--primary": forWhiteText("#ffd200"), "--sidebar": forSidebar("#ffd200") }));
    expect(screen.getByText(`Darkened to ${forSidebar("#ffd200")} so text on it stays readable.`)).toBeInTheDocument();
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

describe("the sign-in page section", () => {
  const welcomeField = () => screen.findByRole("textbox", { name: "Welcome line" });
  const clipboard = (impl: () => Promise<void>) => {
    const writeText = vi.fn(impl);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    return writeText;
  };

  it("shows the sign-in link from signin_url, selectable and read-only", async () => {
    mockBranding(settings({ signin_path: "/o/acme", signin_url: "https://k.example/o/acme" }));
    render();
    const link = await screen.findByRole("textbox", { name: "Sign-in link" });
    expect(link).toHaveValue("https://k.example/o/acme");
    expect(link).toHaveAttribute("readonly");
  });

  it("falls back to the browser's address plus the path when there is no signin_url", async () => {
    mockBranding(settings({ signin_path: "/o/acme", signin_url: null }));
    render();
    expect(await screen.findByRole("textbox", { name: "Sign-in link" })).toHaveValue(`${window.location.origin}/o/acme`);
  });

  it("copies the link and says so", async () => {
    mockBranding(settings({ signin_path: "/o/acme", signin_url: "https://k.example/o/acme" }));
    const { user } = render();
    const copy = await screen.findByRole("button", { name: "Copy link" });
    const writeText = clipboard(() => Promise.resolve()); // after setup, which installs its own clipboard
    await user.click(copy);
    expect(writeText).toHaveBeenCalledWith("https://k.example/o/acme");
    expect(await screen.findByText("Link copied.")).toBeInTheDocument();
  });

  it("says when the copy didn't work", async () => {
    mockBranding(settings({ signin_path: "/o/acme", signin_url: "https://k.example/o/acme" }));
    const { user } = render();
    const copy = await screen.findByRole("button", { name: "Copy link" });
    clipboard(() => Promise.reject(new DOMException("Denied", "NotAllowedError")));
    await user.click(copy);
    expect(await screen.findByText("Couldn't copy. Select it and copy it yourself.")).toBeInTheDocument();
  });

  it("explains a short name that can't be used, with no link to copy", async () => {
    mockBranding(settings({ signin_path: null, signin_url: null }));
    render();
    expect(await screen.findByText("This organisation's short name can't be used in a link. A super admin can change it.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Sign-in link" })).not.toBeInTheDocument();
  });

  it("makes the form dirty on a welcome line and saves it trimmed", async () => {
    const seen = mockBranding();
    const { user } = render();
    expect(await screen.findByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(await welcomeField(), "  Welcome to Acme  ");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts[0]?.signin_welcome).toBe("Welcome to Acme");
    expect(await welcomeField()).toHaveValue("Welcome to Acme");
  });

  it("refuses 121 characters and a pasted bidi control, and sends nothing", async () => {
    const seen = mockBranding();
    const { user } = render();
    const error = "The welcome line is one line of plain text, up to 120 characters.";
    fireEvent.change(await welcomeField(), { target: { value: "a".repeat(121) } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(error)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Welcome line" }), { target: { value: "Welcome \u202e" } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(error)).toBeInTheDocument();
    expect(seen.puts).toEqual([]);
  });

  it("takes 120 characters", async () => {
    const seen = mockBranding();
    const { user } = render();
    fireEvent.change(await welcomeField(), { target: { value: "a".repeat(120) } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts[0]?.signin_welcome).toBe("a".repeat(120));
  });

  it("counts characters as the server does, so 120 emoji fit and 121 don't", async () => {
    const emoji = "\u{1F600}"; // two UTF-16 units, one character
    const seen = mockBranding();
    const { user } = render();
    fireEvent.change(await welcomeField(), { target: { value: emoji.repeat(121) } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("The welcome line is one line of plain text, up to 120 characters.")).toBeInTheDocument();
    expect(seen.puts).toEqual([]);
    fireEvent.change(screen.getByRole("textbox", { name: "Welcome line" }), { target: { value: emoji.repeat(120) } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Branding saved");
    expect(seen.puts[0]?.signin_welcome).toBe(emoji.repeat(120));
  });

  it("doesn't send the welcome line with Use the theme's colours", async () => {
    const seen = mockBranding(settings({ brand_color: "#ffd200", signin_welcome: "Hi" }));
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Use the theme's colours" }));
    await screen.findByText("Back to the theme's colours");
    expect(seen.puts[0]).not.toHaveProperty("signin_welcome");
  });

  it("previews the sign-in page with the unsaved welcome line and the light logo", async () => {
    mockBranding(settings({ logo_light_url: "/l.png", logo_dark_url: "/d.png" }));
    const { user } = render();
    await user.type(await welcomeField(), "Hello there");
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {}); // restored after the test (restoreMocks)
    expect(screen.getByRole("radio", { name: "Dashboard" })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Preview sign-in page" }));
    expect(screen.getByRole("radio", { name: "Sign-in page" })).toBeChecked();
    expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
    const preview = screen.getByRole("group", { name: "Light preview" });
    expect(within(preview).getAllByText("Hello there").length).toBeGreaterThan(0);
    expect(within(preview).queryByText("Top bar")).not.toBeInTheDocument();
    expect(within(preview).getAllByText("Sign in").length).toBeGreaterThan(0);
    // Desktop: the panel is a dark surface, so the dark logo; the tagline gives way to the welcome line.
    expect(within(preview).getByAltText("Organisation logo")).toHaveAttribute("src", "/d.png");
    expect(within(preview).queryByText("Every client's phone line, on one board.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Phone" }));
    const phone = screen.getByRole("group", { name: "Light preview" });
    expect(phone).toHaveAttribute("data-screen", "phone");
    const logos = within(phone).getAllByAltText("Organisation logo");
    expect(logos.some((l) => l.getAttribute("src") === "/l.png")).toBe(true);
    expect(within(phone).getByText("Hello there")).toHaveAttribute("dir", "auto");
  });

  it("shows Keevah's mark and tagline when nothing is branded", async () => {
    mockBranding();
    const { user } = render();
    await user.click(await screen.findByRole("radio", { name: "Sign-in page" }));
    const preview = screen.getByRole("group", { name: "Light preview" });
    expect(within(preview).getByText("Every client's phone line, on one board.")).toBeInTheDocument();
    expect(within(preview).getByText("Keevah administration")).toBeInTheDocument();
    expect(within(preview).getByText("Access is restricted to authorised personnel. Activity is logged.")).toBeInTheDocument();
  });

  it("drops the tagline once a colour is chosen, even with no welcome line", async () => {
    mockBranding();
    const { user } = render();
    await user.type(await brandField(), "#1d3557");
    await user.click(screen.getByRole("radio", { name: "Sign-in page" }));
    expect(within(screen.getByRole("group", { name: "Light preview" })).queryByText("Every client's phone line, on one board.")).not.toBeInTheDocument();
  });

  it("switches Page, Mode and Screen in the sign-in view, with 44 px targets on phones", async () => {
    mockBranding();
    const { user } = render();
    for (const name of ["Dashboard", "Sign-in page"]) {
      expect((await screen.findByRole("radio", { name })).closest("label")).toHaveClass("min-h-11");
    }
    await user.click(screen.getByRole("radio", { name: "Sign-in page" }));
    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveClass("dark");
    await user.click(screen.getByRole("radio", { name: "Phone" }));
    expect(screen.getByRole("group", { name: "Dark preview" })).toHaveAttribute("data-screen", "phone");
    await user.click(screen.getByRole("radio", { name: "Dashboard" }));
    expect(within(screen.getByRole("group", { name: "Dark preview" })).getByText("Top bar")).toBeInTheDocument();
  });
});
