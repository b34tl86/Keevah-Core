import { screen, waitFor } from "@testing-library/react";
import { useForm, useWatch } from "react-hook-form";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import { withCaps } from "@/test/caps";
import { MeetingsSection } from "./MeetingsSection";
import { buildPayload, valuesFrom, type SettingsValues } from "./settings-form";
import type { Tenant } from "@/types/api";

function Harness({ tenant }: { tenant: Tenant }) {
  const form = useForm<SettingsValues>({ defaultValues: valuesFrom(tenant) });
  const watched = useWatch({ control: form.control });
  return (
    <>
      <MeetingsSection form={form} />
      <output data-testid="values">{JSON.stringify({ ...form.getValues(), ...watched })}</output>
    </>
  );
}

describe("MeetingsSection", () => {
  it("shows the switch, the people limit 3 to 10 and the hint", () => {
    renderPage(<Harness tenant={makeTenant()} />);
    expect(screen.getByRole("region", { name: "Meetings" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Meetings" })).not.toBeChecked();
    const select = screen.getByRole("combobox", { name: "People per meeting" });
    expect(select).toHaveValue("6");
    expect(Array.from((select as HTMLSelectElement).options).map((o) => o.value)).toEqual(["3", "4", "5", "6", "7", "8", "9", "10"]);
    expect(
      screen.getByText(
        "Staff can add colleagues, departments and outside numbers to a live call from the dashboard. Each person counts as a call while they're on the line.",
      ),
    ).toBeVisible();
  });

  it("sends the switch and the limit when they are changed", async () => {
    const tenant = makeTenant();
    const { user } = renderPage(<Harness tenant={tenant} />);
    await user.click(screen.getByRole("checkbox", { name: "Meetings" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "People per meeting" }), "8");
    await waitFor(() => expect(JSON.parse(screen.getByTestId("values").textContent!)).toMatchObject({ meetings_enabled: true, meetings_max_people: "8" }));
    const latest = JSON.parse(screen.getByTestId("values").textContent!) as SettingsValues;
    expect(buildPayload(latest, makeMe("admin"), tenant)).toMatchObject({ meetings_enabled: true, meetings_max_people: 8 });
  });

  it("shows and saves the longest time Keeva takes notes", async () => {
    const tenant = makeTenant();
    const { user } = renderPage(<Harness tenant={tenant} />);
    const select = screen.getByRole("combobox", { name: "Longest time Keeva takes notes" });
    expect(select).toHaveValue("60");
    expect(Array.from((select as HTMLSelectElement).options).map((o) => o.value)).toEqual(["10", "15", "20", "30", "45", "60", "0"]);
    await user.selectOptions(select, "20");
    await waitFor(() => expect(JSON.parse(screen.getByTestId("values").textContent!)).toMatchObject({ meetings_notes_minutes: "20" }));
    const latest = JSON.parse(screen.getByTestId("values").textContent!) as SettingsValues;
    expect(buildPayload(latest, makeMe("admin"), tenant)).toMatchObject({ meetings_notes_minutes: 20 });
  });

  it("is not changeable without settings.reception", () => {
    const tenant = makeTenant({ meetings_enabled: true, meetings_max_people: 4 });
    const withoutReception = withCaps(makeMe("manager"), { remove: ["settings.reception"] });
    expect(buildPayload(valuesFrom(tenant), withoutReception, tenant)).not.toHaveProperty("meetings_enabled");
    expect(buildPayload(valuesFrom(tenant), withoutReception, tenant)).not.toHaveProperty("meetings_max_people");
  });
});
