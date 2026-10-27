import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderPage } from "@/test/render";
import { PageHeader } from "./PageHeader";

describe("PageHeader back link", () => {
  it("has a 44px target that reaches upwards only, so it never overlaps the title", () => {
    renderPage(<PageHeader title="Usage" back={{ to: "/settings", label: "Settings" }} />);
    const link = screen.getByRole("link", { name: "Settings" });
    // The line is 20px: the target reaches 24px above it and stops at its foot.
    expect(link).toHaveClass("before:-top-6", "before:bottom-0", "before:inset-x-0");
    expect(link.className).not.toMatch(/before:-inset-y|before:-bottom/);
  });
});
