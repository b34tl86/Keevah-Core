import { describe, expect, it } from "vitest";
import { adjustmentNote } from "./adjustment-note";

describe("adjustmentNote", () => {
  it("says nothing when the colour is used as given", () => {
    expect(adjustmentNote("brand", "light", "#1d3557", "#1d3557")).toBeNull();
    expect(adjustmentNote("accent", "dark", "#ABCDEF", "#abcdef")).toBeNull();
  });

  it("darkens Brand and Sidebar in light mode, and lightens Accent", () => {
    expect(adjustmentNote("brand", "light", "#ffd200", "#846b00")).toBe("Darkened to #846b00 so text on it stays readable.");
    expect(adjustmentNote("sidebar", "light", "#ffd200", "#695500")).toBe("Darkened to #695500 so text on it stays readable.");
    expect(adjustmentNote("accent", "light", "#1a3d7c", "#5c83c9")).toBe("Lightened to #5c83c9 so text on it stays readable.");
  });

  it("says dark mode and turns the direction round there", () => {
    expect(adjustmentNote("brand", "dark", "#1d3557", "#7490b8")).toBe("In dark mode: lightened to #7490b8 so text on it stays readable.");
    expect(adjustmentNote("sidebar", "dark", "#1d3557", "#7490b8")).toBe("In dark mode: lightened to #7490b8 so text on it stays readable.");
    expect(adjustmentNote("accent", "dark", "#eceee9", "#565d66")).toBe("In dark mode: darkened to #565d66 so text on it stays readable.");
  });
});
