import { languageNames, spokenBadge } from "./language";

describe("spokenBadge", () => {
  it("names the languages other than English", () => {
    expect(spokenBadge(["ar"])).toBe("Spoken in Arabic");
    expect(spokenBadge(["ar", "en"])).toBe("Spoken in Arabic, English");
  });
  it("is null for English-only or unknown", () => {
    expect(spokenBadge(["en"])).toBeNull();
    expect(spokenBadge(null)).toBeNull();
    expect(spokenBadge([])).toBeNull();
  });
  it("shows an unknown code in capitals", () => {
    expect(spokenBadge(["zz"])).toBe("Spoken in ZZ");
  });
});

describe("languageNames", () => {
  it("joins names with commas", () => {
    expect(languageNames(["ar", "tl"])).toBe("Arabic, Tagalog");
  });
});
