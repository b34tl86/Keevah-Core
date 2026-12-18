import { act, screen, waitFor } from "@testing-library/react";
import { useForm, useWatch } from "react-hook-form";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import { withCaps } from "@/test/caps";
import { CallRecordingSection } from "./CallRecordingSection";
import { buildPayload, canEditField, FIELD_SECTIONS, isRecordingProblem, SECTIONS, valuesFrom, type SettingsValues } from "./settings-form";
import type { Me, Tenant } from "@/types/api";

let formRef: ReturnType<typeof useForm<SettingsValues>>;
function Harness({ tenant }: { tenant: Tenant }) {
  const form = useForm<SettingsValues>({ defaultValues: valuesFrom(tenant) });
  formRef = form;
  const watched = useWatch({ control: form.control });
  return (
    <>
      <CallRecordingSection form={form} tenant={tenant} />
      <output data-testid="values">{JSON.stringify({ ...form.getValues(), ...watched })}</output>
    </>
  );
}
const values = () => JSON.parse(screen.getByTestId("values").textContent!) as SettingsValues;

describe("CallRecordingSection", () => {
  it("is off by default, with the keep-for choices and the reassurance", () => {
    renderPage(<Harness tenant={makeTenant()} />);
    expect(screen.getByRole("region", { name: "Call recording" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Record calls" })).not.toBeChecked();
    const select = screen.getByRole("combobox", { name: "Keep recordings for" }) as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(["30 days", "90 days", "180 days", "365 days", "Until deleted"]);
    expect(select).toHaveValue("");
    expect(screen.getByRole("checkbox", { name: "Include recordings in backups" })).toBeChecked();
    expect(screen.getByText(/Recordings are encrypted and deleted automatically\./)).toBeVisible();
  });

  it("sends the four fields when recording is turned on", async () => {
    const tenant = makeTenant();
    const { user } = renderPage(<Harness tenant={tenant} />);
    await user.click(screen.getByRole("checkbox", { name: "Record calls" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "Keep recordings for" }), "90");
    await user.click(screen.getByRole("checkbox", { name: "Billing" }));
    await user.click(screen.getByRole("checkbox", { name: "Include recordings in backups" }));
    await waitFor(() => expect(values()).toMatchObject({ call_recording_enabled: true, call_recording_keep_days: "90" }));
    expect(buildPayload(values(), makeMe("admin"), tenant)).toMatchObject({
      call_recording_enabled: true,
      call_recording_keep_days: 90,
      call_recording_excluded_departments: ["billing"],
      call_recording_in_backups: false,
    });
  });

  it("sends null for 'until deleted'", () => {
    const tenant = makeTenant({ call_recording_keep_days: 30 });
    const form = { ...valuesFrom(tenant), call_recording_keep_days: "" as const };
    expect(buildPayload(form, makeMe("admin"), tenant).call_recording_keep_days).toBeNull();
  });

  it("shows the server's notice message by the switch, back at off", async () => {
    renderPage(<Harness tenant={makeTenant()} />);
    act(() => {
      formRef.setValue("call_recording_enabled", false);
      formRef.setError("call_recording_enabled", { type: "server", message: "Add that the call is recorded to the AI notice first." });
    });
    expect(await screen.findByText("Add that the call is recorded to the AI notice first.")).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "Record calls" })).not.toBeChecked();
    expect(isRecordingProblem("Add that the call is recorded to the AI notice first.")).toBe(true);
    expect(
      isRecordingProblem(
        "Turn off call recording first: after this change callers would hear the standard AI notice, which doesn't say the call is recorded.",
      ),
    ).toBe(true);
    expect(isRecordingProblem("Something else")).toBe(false);
  });

  it("lists the organisation's departments, with those not recorded ticked", () => {
    renderPage(<Harness tenant={makeTenant({ call_recording_excluded_departments: ["support"] })} />);
    expect(screen.getByRole("checkbox", { name: "Billing" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Support" })).toBeChecked();
    expect(screen.queryByRole("checkbox", { name: "Sales" })).not.toBeInTheDocument();
  });

  it("still lists an excluded department that has gone, so it can be ticked off", async () => {
    const { user } = renderPage(<Harness tenant={makeTenant({ call_recording_excluded_departments: ["old_sales"] })} />);
    const box = screen.getByRole("checkbox", { name: "Old sales" });
    expect(box).toBeChecked();
    await user.click(box);
    await waitFor(() => expect(values().call_recording_excluded_departments).toEqual([]));
  });

  it("is read-only without recordings.manage, and sends nothing", () => {
    const tenant = makeTenant({ call_recording_enabled: true });
    const me: Me = withCaps(makeMe("manager"), { add: ["settings.view"], remove: ["recordings.manage"] });
    renderPage(<Harness tenant={tenant} />, { me });
    expect(screen.getByRole("checkbox", { name: "Record calls" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Keep recordings for" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Billing" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Include recordings in backups" })).toBeDisabled();
    expect(Object.keys(buildPayload(valuesFrom(tenant), me, tenant)).filter((k) => k.startsWith("call_recording"))).toEqual([]);
  });

  it("maps its fields to the card on the Reception page and recordings.manage", () => {
    for (const field of ["call_recording_enabled", "call_recording_keep_days", "call_recording_excluded_departments", "call_recording_in_backups"]) {
      expect(FIELD_SECTIONS[field]).toBe("call-recording");
      expect(canEditField(makeMe("admin"), field)).toBe(true);
      expect(canEditField(withCaps(makeMe("admin"), { remove: ["recordings.manage"] }), field)).toBe(false);
    }
    expect(SECTIONS.find((s) => s.id === "call-recording")).toMatchObject({ label: "Call recording", page: "receptionist", cap: "recordings.manage" });
  });
});
