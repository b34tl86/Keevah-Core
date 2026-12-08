// The add-to-home-screen files: the manifest, its icons, and the tags in index.html that point at them.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(__dirname, "../..");
const pub = (name: string) => resolve(root, "public", name);
const manifest = JSON.parse(readFileSync(pub("manifest.webmanifest"), "utf8"));
const html = readFileSync(resolve(root, "index.html"), "utf8");

function pngSize(file: string): string {
  const bytes = readFileSync(file);
  return `${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`;
}

describe("web app manifest", () => {
  it("names the app and sets how it opens", () => {
    expect(manifest).toMatchObject({
      name: "Keevah",
      short_name: "Keevah",
      start_url: "/",
      scope: "/",
      display: "standalone",
      theme_color: "#262b33",
      background_color: "#262b33",
    });
  });

  it("lists the three icons", () => {
    expect(manifest.icons).toEqual([
      { src: "/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ]);
  });

  it("has every icon file at the size it declares", () => {
    for (const icon of manifest.icons) expect(pngSize(pub(icon.src.slice(1)))).toBe(icon.sizes);
  });

  it("has a 180 px apple-touch-icon", () => {
    expect(pngSize(pub("apple-touch-icon.png"))).toBe("180x180");
  });

  it("is linked from index.html with the tags phones read", () => {
    expect(html).toContain('<link rel="manifest" href="/manifest.webmanifest" />');
    expect(html).toContain('<meta name="theme-color" content="#262b33" />');
    expect(html).toContain('<link rel="apple-touch-icon" href="/apple-touch-icon.png" />');
    expect(html).toContain('<meta name="apple-mobile-web-app-title" content="Keevah" />');
    expect(html).toContain("viewport-fit=cover");
  });
});

describe("viewport-fit=cover", () => {
  it("keeps the page out from under a notch held sideways", () => {
    const css = readFileSync(resolve(root, "src/index.css"), "utf8");
    expect(css).toContain("padding-inline: env(safe-area-inset-left) env(safe-area-inset-right)");
    expect(css).toContain('[data-slot="sidebar-container"]');
    expect(css).toContain("margin-inline-start: env(safe-area-inset-left)");
  });
});
