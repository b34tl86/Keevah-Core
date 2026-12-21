import { screen, waitFor, within } from "@testing-library/react";
import { useForm, useWatch } from "react-hook-form";
import { makeTenant, renderPage } from "@/test/render";
import { DepartmentsSection } from "./DepartmentsSection";
import { StaffSection } from "./StaffSection";
import { valuesFrom, type SettingsValues } from "./settings-form";
import type { Tenant } from "@/types/api";

const tenant = makeTenant({
  department_extensions: { billing: "1001", support: "1002" },
  department_options: { support: { transfer: "cold" } } as never,
  staff_directory: [
    { name: "Mia Park", extension: "1030", department: "billing", email: "mia@example.com", send_notes: "always" },
    { name: "Leo Grant", extension: "1031", department: "support", email: "leo@example.com", send_notes: "never" },
  ],
});

function Harness({ value }: { value: Tenant }) {
  const form = useForm<SettingsValues>({ defaultValues: valuesFrom(value) });
  const watched = useWatch({ control: form.control, name: "staff" });
  return (
    <>
      <DepartmentsSection form={form} tenantId={value.id} savedNames={new Set(Object.keys(value.department_extensions))} />
      <StaffSection form={form} tenant={value} />
      <output data-testid="staff">{JSON.stringify(watched)}</output>
    </>
  );
}

describe("icon choices in the Departments and Staff directory lists", () => {
  it("names each department choice in words, with an icon, and says what it does on hover", async () => {
    const { user } = renderPage(<Harness value={tenant} />);
    const rings = screen.getByRole("radiogroup", { name: "Rings for billing" });
    expect(within(rings).getByRole("radio", { name: "Department" })).toBeChecked();
    expect(within(rings).getByRole("radio", { name: "Fallback" })).not.toBeChecked();
    expect(rings.querySelectorAll("svg")).toHaveLength(2);
    await user.hover(within(rings).getByText("Fallback"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Fallback: rings the fallback extension instead");
  });

  it("says what Cold and Warm do on hover", async () => {
    const { user } = renderPage(<Harness value={tenant} />);
    const transfer = screen.getByRole("radiogroup", { name: "Transfer for billing" });
    expect(within(transfer).getByRole("radio", { name: "Warm" })).toBeChecked();
    await user.hover(within(transfer).getByText("Cold"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Cold: puts the caller straight through");
  });

  it("makes Send notes a choice of three, each with a hint, and keeps the choice", async () => {
    const { user } = renderPage(<Harness value={tenant} />);
    const mia = screen.getByRole("radiogroup", { name: "Send notes for Mia Park" });
    expect(within(mia).getByRole("radio", { name: "Always" })).toBeChecked();
    await user.click(within(mia).getByRole("radio", { name: "Ask them" }));
    await waitFor(() => expect(JSON.parse(screen.getByTestId("staff").textContent!)[0].send_notes).toBe("ask"));
    await user.hover(within(mia).getByText("Never"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Never: no call notes");
  });

  it("doesn't offer Ask them in a Cold department, and says why on hover", async () => {
    const { user } = renderPage(<Harness value={tenant} />);
    const leo = screen.getByRole("radiogroup", { name: "Send notes for Leo Grant" });
    expect(within(leo).getByRole("radio", { name: "Ask them" })).toBeDisabled();
    await user.hover(within(leo).getByText("Ask them"));
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Ask them isn't offered in a Cold department");
  });

  it("shows a long department and email in full on hover", () => {
    renderPage(<Harness value={tenant} />);
    expect(screen.getAllByRole("combobox", { name: "Department" })[0]).toHaveAttribute("title", "Billing");
    expect(screen.getAllByRole("textbox", { name: "Email" })[0]).toHaveAttribute("title", "mia@example.com");
  });
});
