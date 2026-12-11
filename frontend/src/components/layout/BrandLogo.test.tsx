import { screen } from "@testing-library/react";
import { makeMe, renderRoutes } from "@/test/render";
import type { Branding } from "@/types/api";
import { BrandLogo } from "./BrandLogo";

async function show(branding: Branding | null) {
  const me = makeMe("owner");
  me.active = { ...me.active!, branding };
  renderRoutes(
    [
      {
        path: "/",
        element: (
          <>
            <p>ready</p>
            <BrandLogo />
          </>
        ),
      },
    ],
    { path: "/", me },
  );
  await screen.findByText("ready");
}

const base = { color_light: null, color_dark: null, color_sidebar: null, theme: "keevah", accent_light: null, accent_dark: null, font: "fira_sans", font_faces: [] };

describe("BrandLogo", () => {
  it("renders nothing without branding", async () => {
    await show(null);
    expect(document.querySelector("img")).toBeNull();
  });

  it("renders nothing when branding has no logo", async () => {
    await show({ ...base, logo_light_url: null, logo_dark_url: null });
    expect(document.querySelector("img")).toBeNull();
  });

  it("shows the light logo in light and the dark one under .dark, alt = organisation name", async () => {
    await show({
      ...base,
      logo_light_url: "/l.png?tenant_id=7&v=1",
      logo_dark_url: "/d.png?tenant_id=7&v=1",
    });
    const imgs = await screen.findAllByAltText("Acme Corp", { exact: false });
    expect(imgs).toHaveLength(2);
    const [light, dark] = imgs;
    expect(light).toHaveAttribute("src", "/l.png?tenant_id=7&v=1");
    expect(light).toHaveClass("dark:hidden");
    expect(dark).toHaveAttribute("src", "/d.png?tenant_id=7&v=1");
    expect(dark).toHaveClass("hidden", "dark:block");
  });

  it("falls back to the light logo on a light plate when there is no dark logo", async () => {
    await show({
      ...base,
      logo_light_url: "/l.png?tenant_id=7&v=1",
      logo_dark_url: null,
    });
    const img = await screen.findByAltText("Acme Corp", { exact: false });
    expect(document.querySelectorAll("img")).toHaveLength(1);
    expect(img).toHaveClass("dark:bg-white");
    expect(img).not.toHaveClass("dark:hidden");
  });
});
