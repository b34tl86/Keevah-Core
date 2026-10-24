import { makeTenant } from "@/test/render";
import {
  buildPayload,
  makeSchema,
  normaliseDepartmentName,
  resolveServerErrors,
  valuesFrom,
  type SettingsValues,
} from "./settings-form";

const values = (overrides: Partial<SettingsValues> = {}): SettingsValues => ({ ...valuesFrom(makeTenant()), ...overrides });

describe("normaliseDepartmentName", () => {
  it.each([
    ["Sales Team", "sales_team"],
    ["  Billing  ", "billing"],
    ["After\tHours  Support", "after_hours_support"],
    ["", ""],
  ])("%j -> %j", (input, expected) => {
    expect(normaliseDepartmentName(input)).toBe(expected);
  });
});

describe("valuesFrom", () => {
  it("starts the password blank and the port as text", () => {
    expect(valuesFrom(makeTenant())).toMatchObject({
      ami_password: "",
      pbx_port: "5038",
      departments: [
        { name: "billing", extension: "1001" },
        { name: "support", extension: "1002" },
      ],
    });
  });
});

describe("buildPayload", () => {
  it("sends only PBX/AI fields for an admin and drops blank department rows", () => {
    const body = buildPayload(
      values({
        pbx_host: " 10.0.0.9 ",
        pbx_port: "7777",
        departments: [
          { name: "Sales Team", extension: " 1003 " },
          { name: " ", extension: "" },
        ],
      }),
      false,
    );
    expect(body).toEqual({
      pbx_host: "10.0.0.9",
      pbx_port: 7777,
      ami_username: "aiuser",
      ai_persona_prompt: "You are the receptionist for Acme Corp.",
      ai_voice: "Aoede",
      receptionist_name: "",
      noise_reduction: true,
      time_zone: "UTC",
      opening_hours: null,
      retention_days: null,
      ai_fallback_extension: "100",
      notification_email: null,
      email_trigger: "all",
      smtp_host: null,
      smtp_port: null,
      smtp_username: null,
      smtp_from_email: null,
      smtp_use_tls: true,
      department_extensions: { sales_team: "1003" },
    });
  });

  it("adds the password only when one was typed, and the org fields only for super admins", () => {
    expect(buildPayload(values({ ami_password: "pw" }), false)).toMatchObject({ ami_password: "pw" });
    expect(buildPayload(values({ is_active: false }), true)).toMatchObject({
      name: "Acme Corp",
      subdomain: "acme",
      is_active: false,
    });
  });
});

describe("makeSchema", () => {
  const issues = (schema: ReturnType<typeof makeSchema>, input: SettingsValues) => {
    const result = schema.safeParse(input);
    return result.success ? [] : result.error.issues.map((i) => i.path.join("."));
  };

  it("accepts the server's values", () => {
    expect(issues(makeSchema(false), values())).toEqual([]);
    expect(issues(makeSchema(true), values())).toEqual([]);
  });

  it("validates name and subdomain only for super admins", () => {
    const bad = values({ name: " ", subdomain: "-Bad-" });
    expect(issues(makeSchema(false), bad)).toEqual([]);
    expect(issues(makeSchema(true), bad)).toEqual(["name", "subdomain"]);
  });

  it("checks port range, host pattern and digits-only extensions", () => {
    const bad = values({ pbx_port: "70000", pbx_host: "bad host", ai_fallback_extension: "10a" });
    expect(issues(makeSchema(false), bad)).toEqual(["pbx_host", "pbx_port", "ai_fallback_extension"]);
  });

  it("flags the later duplicate, half-filled rows, and ignores blank ones", () => {
    const bad = values({
      departments: [
        { name: "billing", extension: "1001" },
        { name: "Billing", extension: "1002" },
        { name: "", extension: "1003" },
        { name: "2nd_floor", extension: "" },
        { name: "", extension: "" },
      ],
    });
    expect(issues(makeSchema(false), bad)).toEqual([
      "departments.1.name",
      "departments.2.name",
      "departments.3.name",
      "departments.3.extension",
    ]);
  });
});

describe("resolveServerErrors", () => {
  const rows = values({
    departments: [
      { name: "", extension: "" },
      { name: "Sales Team", extension: "12x" },
    ],
  });

  it("maps fields directly and sorts them in page order", () => {
    const { fields, other } = resolveServerErrors(
      { ai_fallback_extension: "bad ext", pbx_port: "too big" },
      values(),
      false,
    );
    expect(fields).toEqual([
      { path: "pbx_port", message: "too big" },
      { path: "ai_fallback_extension", message: "bad ext" },
    ]);
    expect(other).toEqual([]);
  });

  it("puts department errors on the matching row: extension for a value, name for a key", () => {
    const { fields } = resolveServerErrors(
      { "department_extensions.sales_team": "bad value", "department_extensions.sales_team.[key]": "bad key" },
      rows,
      false,
    );
    expect(fields).toEqual([
      { path: "departments.1.name", message: "bad key" },
      { path: "departments.1.extension", message: "bad value" },
    ]);
  });

  it("reports what it can't place, including super-admin fields for an admin", () => {
    const { fields, other } = resolveServerErrors(
      { name: "too long", "department_extensions.ghost": "nope", mystery: "huh" },
      rows,
      false,
    );
    expect(fields).toEqual([]);
    expect(other).toEqual(["Organisation name: too long", "Department ghost: nope", "huh"]);
  });
});
