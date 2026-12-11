// Brand colours kept readable, worked out in OKLCH.
// A copy of backend/services/branding.py; keep the two in step (same test vectors).
import { themeOf } from "@/theme/themes";

const MIN_CONTRAST = 4.5;
/** White text on the sidebar: 7:1, so its quieter text reaches 4.5:1 and the yellow marker 3:1 on it. */
const SIDEBAR_CONTRAST = 7;
const STEP = 0.01;
type Rgb = [number, number, number];

export function normalise(value: string): string {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/.exec(typeof value === "string" ? value.trim().toLowerCase() : "");
  const digits = m?.[1];
  if (!digits) throw new Error(`not a hex colour: ${String(value)}`);
  const h = digits.length === 3 ? [...digits].map((c) => c + c).join("") : digits;
  return `#${h}`;
}

function toRgb(hex: string): Rgb {
  const h = normalise(hex).slice(1);
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255) as Rgb;
}

const lin = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const delin = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);

function luminance(hex: string): number {
  const [r, g, b] = toRgb(hex).map(lin) as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(aHex: string, bHex: string): number {
  const la = luminance(aHex);
  const lb = luminance(bHex);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

export function toOklch(hex: string): [number, number, number] {
  const [r, g, b] = toRgb(hex).map(lin) as Rgb;
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const labL = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s;
  const labA = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const labB = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  const hue = ((Math.atan2(labB, labA) * 180) / Math.PI + 360) % 360;
  return [labL, Math.hypot(labA, labB), hue];
}

function linearRgb(lightness: number, chroma: number, hue: number): Rgb {
  const a = chroma * Math.cos((hue * Math.PI) / 180);
  const b = chroma * Math.sin((hue * Math.PI) / 180);
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}

const inGamut = (rgb: Rgb) => rgb.every((c) => c >= -1e-6 && c <= 1 + 1e-6);

// Clip to sRGB by reducing chroma (bisection), keeping lightness and hue.
function toHex(lightness: number, chroma: number, hue: number): string {
  let c = chroma;
  if (!inGamut(linearRgb(lightness, c, hue))) {
    let lo = 0;
    let hi = chroma;
    for (let i = 0; i < 30; i++) {
      const mid = (lo + hi) / 2;
      if (inGamut(linearRgb(lightness, mid, hue))) lo = mid;
      else hi = mid;
    }
    c = lo;
  }
  return (
    "#" +
    linearRgb(lightness, c, hue)
      .map((v) => Math.round(Math.min(1, Math.max(0, delin(Math.max(0, v)))) * 255).toString(16).padStart(2, "0"))
      .join("")
  );
}

/** Moves the colour's OKLCH lightness (hue kept) until it reaches `ratio` against every colour in `against`, and
 *  `also` holds for it when given. */
function adjust(hex: string, against: string[], direction: 1 | -1, ratio = MIN_CONTRAST, also?: (c: string) => boolean): string {
  const start = normalise(hex);
  const passes = (c: string) => against.every((a) => contrast(c, a) >= ratio) && (!also || also(c));
  if (passes(start)) return start;
  let [lightness, chroma, hue] = toOklch(start);
  for (let i = 0; i < 101; i++) {
    lightness = Math.min(1, Math.max(0, lightness + direction * STEP));
    const candidate = toHex(lightness, chroma, hue);
    if (passes(candidate)) return candidate;
  }
  return direction < 0 ? "#000000" : "#ffffff";
}

/** Light buttons and links: darken until the theme's primary-foreground on it, and it on the theme's background and card, reach the theme's ratio. */
export const forWhiteText = (hex: string, theme = "keevah"): string => {
  const t = themeOf(theme);
  return adjust(hex, [t.light["primary-foreground"]!, t.light.background!, t.light.card!], -1, t.ratio);
};

/** The sidebar's quieter text, color-mix(in srgb,#fff 80%,<sidebar>) (src/theme/branding.ts), as the browser mixes
 *  it, rounded half up. */
export function sidebarQuiet(hex: string): string {
  const h = normalise(hex);
  return `#${[1, 3, 5].map((i) => Math.floor(255 * 0.8 + parseInt(h.slice(i, i + 2), 16) * 0.2 + 0.5).toString(16).padStart(2, "0")).join("")}`;
}

/**
 * Light sidebar: darken until white text reaches 7:1 (or the theme's ratio, if higher). On a theme that asks more than
 * 4.5:1 (High Contrast) the sidebar's quieter text, 80 % white over it, must reach that ratio too; at 4.5:1, 7:1 white
 * already gives it, so Keevah's values are part 1's.
 */
export const forSidebar = (hex: string, theme = "keevah"): string => {
  const ratio = themeOf(theme).ratio;
  const quiet = ratio > MIN_CONTRAST ? (c: string) => contrast(sidebarQuiet(c), c) >= ratio : undefined;
  return adjust(hex, ["#ffffff"], -1, Math.max(SIDEBAR_CONTRAST, ratio), quiet);
};

/** Dark mode: lighten until the theme's dark primary-foreground on it, and it on the dark background, card and popover, reach the theme's ratio. */
export const forDarkText = (hex: string, theme = "keevah"): string => {
  const t = themeOf(theme);
  return adjust(hex, [t.dark["primary-foreground"]!, t.dark.background!, t.dark.card!, t.dark.popover!], 1, t.ratio);
};

/** Light accent: lighten until the theme's accent-foreground on it reaches the theme's ratio. */
export const accentLight = (hex: string, theme = "keevah"): string => {
  const t = themeOf(theme);
  return adjust(hex, [t.light["accent-foreground"]!], 1, t.ratio);
};

/** Dark accent: darken until the theme's dark accent-foreground on it reaches the theme's ratio. */
export const accentDark = (hex: string, theme = "keevah"): string => {
  const t = themeOf(theme);
  return adjust(hex, [t.dark["accent-foreground"]!], -1, t.ratio);
};
