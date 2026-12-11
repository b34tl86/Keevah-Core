import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";
import { FONT_SHEETS } from "@/theme/fonts";
import { server, testFile } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import { BrandingPage } from "./BrandingPage";
import { fontFile, mockBranding, settings } from "./test-utils";

const render = () => renderPage(<BrandingPage />, { path: "/settings/branding", me: makeMe("admin") });
const previewLinks = () => [...document.querySelectorAll("link[data-font-preview]")].map((l) => l.getAttribute("href"));
const typefaces = () => screen.findByRole("radiogroup", { name: "Typeface" });
const uploadButton = () => screen.getByRole("button", { name: "Upload a font" });
const licence = () => screen.getByRole("checkbox", { name: "We have the right to use this font" });
const woff2 = (name = "acme-bold.woff2") => testFile(["wOF2…"], name, "font/woff2");

afterEach(() => {
  for (const l of document.querySelectorAll("link[data-font-preview],link[data-org-font]")) l.remove();
});

describe("the typeface list", () => {
  it("lists the typefaces as radios, each name in its own face, the saved one checked", async () => {
    mockBranding(settings({ font: "noto_sans" }));
    render();
    const group = await typefaces();
    const families: Record<string, string> = {
      "Fira Sans": "Fira Sans",
      Inter: "Inter",
      "IBM Plex Sans": "IBM Plex Sans",
      "Noto Sans": "Noto Sans",
      "IBM Plex Sans Arabic": "IBM Plex Sans Arabic",
    };
    expect(within(group).getAllByRole("radio").map((r) => r.getAttribute("value"))).toEqual([
      "fira_sans",
      "inter",
      "ibm_plex_sans",
      "noto_sans",
      "ibm_plex_sans_arabic",
      "uploaded",
    ]);
    for (const [name, family] of Object.entries(families)) {
      const radio = within(group).getByRole("radio", { name });
      // The name the radio is known by is the one drawn in the face.
      const label = document.getElementById(radio.getAttribute("aria-labelledby")!)!;
      expect(label).toHaveTextContent(name);
      expect(label.style.fontFamily.split(",")[0]!.replace(/"/g, "").trim()).toBe(family);
    }
    expect(within(group).getByRole("radio", { name: "Noto Sans" })).toBeChecked();
  });

  it("loads the regular sheet of each bundled font when the page opens, and nothing heavier", async () => {
    mockBranding();
    render();
    await typefaces();
    await waitFor(() =>
      expect(previewLinks().sort()).toEqual(
        [FONT_SHEETS.inter[0], FONT_SHEETS.ibm_plex_sans[0], FONT_SHEETS.noto_sans[0], FONT_SHEETS.ibm_plex_sans_arabic[0]].sort(),
      ),
    );
  });

  it("shows a chosen font in the preview with all its weights, and sends nothing until Save", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.click(within(await typefaces()).getByRole("radio", { name: "Inter" }));
    await waitFor(() => expect(previewLinks()).toEqual(expect.arrayContaining(FONT_SHEETS.inter)));
    const preview = screen.getByRole("group", { name: "Light preview" });
    expect(preview.style.fontFamily).toMatch(/^"?Inter"?,/);
    expect(seen.puts).toEqual([]);
    expect(document.querySelector("link[data-org-font]")).toBeNull();
  });

  it("offers the uploaded font only once there's a file", async () => {
    mockBranding();
    render();
    const uploaded = within(await typefaces()).getByRole("radio", { name: "Uploaded font" });
    expect(uploaded).toBeDisabled();
    expect(uploaded).toHaveAccessibleDescription("Upload a font file first.");
  });

  it("offers the uploaded font in its own face when there is a file", async () => {
    mockBranding(settings({ fonts: [fontFile("400")], fonts_total_bytes: 40 * 1024 }));
    render();
    const uploaded = within(await typefaces()).getByRole("radio", { name: "Uploaded font" });
    expect(uploaded).toBeEnabled();
    const label = document.getElementById(uploaded.getAttribute("aria-labelledby")!)!;
    expect(label.style.fontFamily).toContain("Keevah Org Font Preview");
  });
});

describe("uploading a font", () => {
  it("names the weights the way people know them", async () => {
    mockBranding();
    render();
    const slot = await screen.findByRole("combobox", { name: "Weight" });
    expect(within(slot).getAllByRole("option").map((o) => [o.getAttribute("value"), o.textContent])).toEqual([
      ["400", "Regular (400)"],
      ["500", "Medium (500)"],
      ["600", "Semibold (600)"],
      ["700", "Bold (700)"],
      ["variable", "Variable (all weights)"],
    ]);
    expect(screen.getByText(".woff2 or .woff, up to 500 KB per file and 1.5 MB in all. One variable font, or up to four weights.")).toBeInTheDocument();
  });

  it("stays off until the licence box is ticked, then sends the file and the confirmation to the chosen weight", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.selectOptions(await screen.findByRole("combobox", { name: "Weight" }), "700");
    await user.upload(screen.getByLabelText("Font file"), woff2());
    expect(uploadButton()).toHaveAttribute("aria-disabled", "true");
    await user.click(uploadButton());
    expect(seen.uploads).toEqual([]);
    await user.click(licence());
    expect(uploadButton()).not.toHaveAttribute("aria-disabled", "true");
    await user.click(uploadButton());
    await waitFor(() => expect(seen.uploads).toEqual([{ slot: "700", name: "acme-bold.woff2", licence: "true" }]));
    const files = await screen.findByRole("list", { name: "Font files" });
    expect(within(files).getByText("Bold (700)")).toBeInTheDocument();
    // Stored at once, like a logo, and the uploaded font can be chosen now (and is, for Save).
    expect(seen.puts).toEqual([]);
    expect(within(await typefaces()).getByRole("radio", { name: "Uploaded font" })).toBeEnabled();
    expect(within(await typefaces()).getByRole("radio", { name: "Uploaded font" })).toBeChecked();
    // Each upload is confirmed on its own.
    expect(licence()).not.toBeChecked();
  });

  it("asks for a file before uploading", async () => {
    const seen = mockBranding();
    const { user } = render();
    await user.click(await screen.findByRole("checkbox", { name: "We have the right to use this font" }));
    await user.click(uploadButton());
    expect(await screen.findByText("Choose a font file to upload.")).toBeInTheDocument();
    expect(seen.uploads).toEqual([]);
  });

  it("shows the server's message when a font is refused", async () => {
    mockBranding();
    server.use(
      http.put("/api/tenants/7/branding/font/:slot", () =>
        HttpResponse.json({ detail: "This is a variable font. Upload it as the variable font." }, { status: 422 }),
      ),
    );
    const { user } = render();
    await user.upload(await screen.findByLabelText("Font file"), woff2("acme-vf.woff2"));
    await user.click(licence());
    await user.click(uploadButton());
    expect(await screen.findByText("This is a variable font. Upload it as the variable font.")).toBeInTheDocument();
  });

  it("removes a file at once, and goes back to the saved typeface when the last one goes", async () => {
    const seen = mockBranding(settings({ font: "uploaded", fonts: [fontFile("400")], fonts_total_bytes: 40 * 1024 }));
    const { user } = render();
    const files = await screen.findByRole("list", { name: "Font files" });
    expect(within(files).getByText("Regular (400)")).toBeInTheDocument();
    expect(screen.getByText("40 KB of 1.5 MB used")).toBeInTheDocument();
    await user.click(within(files).getByRole("button", { name: "Remove Regular (400)" }));
    await waitFor(() => expect(seen.removals).toEqual(["400"]));
    const group = await typefaces();
    await waitFor(() => expect(within(group).getByRole("radio", { name: "Fira Sans" })).toBeChecked());
    expect(within(group).getByRole("radio", { name: "Uploaded font" })).toBeDisabled();
    expect(screen.queryByRole("list", { name: "Font files" })).not.toBeInTheDocument();
  });
});
