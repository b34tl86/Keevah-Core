import { THEME_KEYS, THEME_VARS, THEMES, themeOf } from "@/theme/themes";
import { tokens } from "@/test/contrast.test";

describe("themes", () => {
  it("lists the six themes in picker order", () => {
    expect(THEME_KEYS).toEqual(["keevah", "corporate_blue", "emerald", "slate", "sand", "high_contrast"]);
    expect(THEME_KEYS.map((k) => THEMES[k].label)).toEqual([
      "Keevah", "Corporate Blue", "Emerald", "Slate", "Sand", "High Contrast",
    ]);
  });

  it("sets the same variables in light and dark on every theme", () => {
    expect(THEME_VARS).toHaveLength(32);
    for (const key of THEME_KEYS) {
      expect(Object.keys(THEMES[key].light)).toEqual([...THEME_VARS]);
      expect(Object.keys(THEMES[key].dark)).toEqual([...THEME_VARS]);
    }
  });

  it("makes keevah exactly today's index.css, so it never needs overrides", () => {
    const pick = (t: Record<string, string>) => Object.fromEntries(THEME_VARS.map((v) => [v, t[v]]));
    expect(THEMES.keevah.light).toEqual(pick(tokens(":root")));
    expect(THEMES.keevah.dark).toEqual(pick(tokens(".dark")));
  });

  it("falls back to keevah for an unknown key, and asks 7:1 only of High Contrast", () => {
    expect(themeOf("nope")).toBe(THEMES.keevah);
    expect(themeOf(null)).toBe(THEMES.keevah);
    expect(themeOf(undefined)).toBe(THEMES.keevah);
    expect(THEME_KEYS.filter((k) => THEMES[k].ratio === 7)).toEqual(["high_contrast"]);
  });
});
