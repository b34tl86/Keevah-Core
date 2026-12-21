import { screen, waitFor } from "@testing-library/react";
import { useForm } from "react-hook-form";
import { makeTenant, renderPage } from "@/test/render";
import { ReceptionistSection } from "./ReceptionistSection";
import { valuesFrom, type SettingsValues } from "./settings-form";
import { isSwitchedOff, switchedOffCount } from "./switched-off";

function Harness({ prompt }: { prompt: string }) {
  const form = useForm<SettingsValues>({ defaultValues: valuesFrom(makeTenant({ ai_persona_prompt: prompt })) });
  return <ReceptionistSection form={form} />;
}

describe("switched-off lines", () => {
  it("are the lines that start with //, after any spaces", () => {
    expect(["//off", "  // off", "\t//", "Visit https://x.com", "# Heading", "/ one"].map(isSwitchedOff)).toEqual([
      true, true, true, false, false, false,
    ]);
    expect(switchedOffCount("a\r\n// b\n  // c\nd")).toBe(2);
  });

  it("explains the // under the box", () => {
    renderPage(<Harness prompt="Hello" />);
    expect(screen.getByText(/Start a line with \/\/ to switch it off/)).toBeVisible();
  });

  it("leaves a box with no switched-off line as it is", () => {
    renderPage(<Harness prompt={"Be kind.\nVisit https://acme.com"} />);
    expect(screen.queryByTestId("instructions-lines")).not.toBeInTheDocument();
    expect(screen.queryByText(/switched off$/)).not.toBeInTheDocument();
  });

  it("crosses out the switched-off lines, keeps their text, and counts them", () => {
    renderPage(<Harness prompt={"Be kind.\n// Closed Friday.\n  // Holiday hours.\nTake messages."} />);
    const box = screen.getByRole("textbox", { name: "Persona & instructions" });
    expect(box).toHaveValue("Be kind.\n// Closed Friday.\n  // Holiday hours.\nTake messages.");
    const off = [...screen.getByTestId("instructions-lines").querySelectorAll("[data-off]")].map((el) => el.textContent);
    expect(off).toEqual(["// Closed Friday.\n", "  // Holiday hours.\n"]);
    expect(screen.getByText("2 lines switched off")).toBeVisible();
  });

  it("follows typing: a line switched off as it's written", async () => {
    const { user } = renderPage(<Harness prompt="Be kind." />);
    const box = screen.getByRole("textbox", { name: "Persona & instructions" });
    await user.click(box);
    await user.keyboard("{End}{Enter}// later");
    await waitFor(() => expect(screen.getByText("1 line switched off")).toBeVisible());
    expect(screen.getByTestId("instructions-lines").querySelector("[data-off]")!.textContent).toBe("// later");
  });
});
