import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { InfoTip } from "@/components/common/InfoTip";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldLabel } from "@/components/ui/field";
import { PageLabel } from "./page-label";
import { SoleSection } from "./sole-section";
import { SettingsSection } from "./SettingsSection";

describe("SettingsSection", () => {
  it("header is one row: title, ?, action", () => {
    render(
      <SettingsSection id="fallback" title="Fallback extension" description="Visible." info="Hidden." action={<Button>Upload</Button>}>
        x
      </SettingsSection>,
    );
    const heading = screen.getByRole("heading", { name: "Fallback extension" });
    const header = heading.closest("[data-slot=card-header]")!;
    expect(header).not.toHaveClass("border-b");
    expect(screen.getByText("Visible.")).toBeVisible();
    expect(screen.getByRole("button", { name: "More about Fallback extension" })).toBeInTheDocument();
    expect(header).toContainElement(screen.getByRole("button", { name: "Upload" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("a section titled like its page drops its header", () => {
    render(
      <PageLabel.Provider value="Staff directory">
        <SettingsSection id="staff" title="Staff directory" description="People callers can ask for by name." info="Intro.">
          x
        </SettingsSection>
      </PageLabel.Provider>,
    );
    expect(screen.queryByRole("heading", { name: "Staff directory" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Staff directory" })).toBeInTheDocument();
    expect(screen.queryByText("People callers can ask for by name.")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "More about Staff directory" })).toBeInTheDocument();
  });

  it("a one-card page shows its explanation, never a lone ?", () => {
    render(
      <SoleSection value={true}>
        <SettingsSection id="receptionist" title="Voice and greeting" info="Who the receptionist is, what it knows, and how it sounds.">
          x
        </SettingsSection>
      </SoleSection>,
    );
    expect(screen.getByText("Who the receptionist is, what it knows, and how it sounds.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "More about Voice and greeting" })).not.toBeInTheDocument();
  });

  it("? beside a checkbox label doesn't tick it", async () => {
    const user = userEvent.setup();
    render(
      <Field orientation="horizontal">
        <Checkbox id="n" />
        <div className="flex items-center gap-1">
          <FieldLabel htmlFor="n">Noise</FieldLabel>
          <InfoTip label="Noise">Steady sounds are turned down.</InfoTip>
        </div>
      </Field>,
    );
    await user.click(screen.getByRole("button", { name: "More about Noise" }));
    expect(screen.getByRole("checkbox", { name: "Noise" })).not.toBeChecked();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
