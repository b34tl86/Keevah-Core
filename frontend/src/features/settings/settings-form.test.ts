import { makeTenant } from "@/test/render";
import {
  buildPayload,
  DEFAULT_NOTICE_TEMPLATE,
  NOTICE_NAME_LENGTH,
  isNoticeProblem,
  makeSchema,
  noticeLength,
  normaliseDepartmentName,
  resolveServerErrors,
  suggestedWiring,
  valuesFrom,
  wiringClashField,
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
      makeTenant(),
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
      ring_seconds: 25,
      max_call_minutes: 30,
      silence_prompt_seconds: 15,
      silence_hangup_seconds: 30,
      ai_fallback_extension: "100",
      notification_email: null,
      email_trigger: "all",
      email_include_transcript: false,
      department_extensions: { sales_team: "1003" },
    });
  });

  it("adds the password only when one was typed, and the org fields only for super admins", () => {
    expect(buildPayload(values({ ami_password: "pw" }), false, makeTenant())).toMatchObject({ ami_password: "pw" });
    expect(buildPayload(values({ is_active: false }), true, makeTenant())).toMatchObject({
      name: "Acme Corp",
      subdomain: "acme",
      is_active: false,
    });
  });

  it("sends the notice wording only when it changed, with empty as the standard wording", () => {
    const saved = makeTenant({ ai_notice_template: "Acme's AI line. Calls are recorded." });
    const from = (template: string) => buildPayload({ ...valuesFrom(saved), ai_notice_template: template }, false, saved);
    // A wording that no longer fits (say, after a rename) must not block saving everything else.
    expect(from("Acme's AI line. Calls are recorded.")).not.toHaveProperty("ai_notice_template");
    expect(from("  Acme's AI line. Calls are recorded. ")).not.toHaveProperty("ai_notice_template");
    expect(from("  ")).toMatchObject({ ai_notice_template: null });
    expect(from(" New AI words, recorded. ")).toMatchObject({ ai_notice_template: "New AI words, recorded." });
    expect(buildPayload(values({ ai_notice_template: "" }), false, makeTenant())).not.toHaveProperty("ai_notice_template");
  });

  it("sends the wiring for super admins only, with blank as none", () => {
    const changed = values({ asterisk_trunk: " globex-pbx ", asterisk_context: "" });
    expect(buildPayload(changed, true, makeTenant())).toMatchObject({ asterisk_trunk: "globex-pbx", asterisk_context: null });
    expect(buildPayload(changed, false, makeTenant())).not.toHaveProperty("asterisk_trunk");
    expect(buildPayload(changed, false, makeTenant())).not.toHaveProperty("asterisk_context");
  });

  it("sends a wiring name only when it changed, so a save for another reason never touches it", () => {
    const wired = buildPayload(values({ asterisk_trunk: " acme-pbx " }), true, makeTenant());
    expect(wired).not.toHaveProperty("asterisk_trunk");
    expect(wired).not.toHaveProperty("asterisk_context");

    const unwired = makeTenant({ asterisk_trunk: null, asterisk_context: null });
    const blank = buildPayload({ ...valuesFrom(unwired), receptionist_name: "Sarah" }, true, unwired);
    expect(blank).not.toHaveProperty("asterisk_trunk");
    expect(blank).not.toHaveProperty("asterisk_context");
  });
});

describe("the AI notice", () => {
  it("shows the server's standard wording (backend/services/ai_notice.py DEFAULT), word for word", () => {
    expect(DEFAULT_NOTICE_TEMPLATE).toBe(
      "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call is transcribed.",
    );
  });

  it("is counted as the API counts it: names filled in, a receptionist name at 40, spaces collapsed", () => {
    expect(noticeLength("{organisation}", "Acme Corp")).toBe(9);
    expect(noticeLength("{receptionist_name}", "Acme Corp")).toBe(40);
    expect(noticeLength("  Hi   {organisation}\tAI ", "Acme")).toBe("Hi Acme AI".length);
    expect(noticeLength("{company} AI", "Acme")).toBe("{company} AI".length);
    expect(noticeLength("Café 👋 AI", "x")).toBe(9); // characters, not UTF-16 units
  });

  it("counts a possessive as the API does: names ending in s take only an apostrophe, at the 240 boundary", () => {
    expect(noticeLength("{organisation}'s", "Harbourline Logistics")).toBe("Harbourline Logistics'".length);
    expect(noticeLength("{organisation}'s", "Acme")).toBe("Acme's".length);
    expect(noticeLength("{organisation}\u2019S", "Harbourline Logistics")).toBe("Harbourline Logistics'".length);
    expect(noticeLength("{organisation}'s", "Lloyd's")).toBe("Lloyd's".length);
    // the receptionist's name is counted at 40 characters, so 'x...x's' is 42
    expect(noticeLength("{receptionist_name}'s", "Acme")).toBe(NOTICE_NAME_LENGTH + 2);
    for (const apostrophe of ["\u2018", "\u02bc", "\u00b4", "`"]) {
      expect(noticeLength(`{organisation}${apostrophe}s`, "Harbourline Logistics")).toBe("Harbourline Logistics'".length);
    }
    const atLimit = `{organisation}'s ${"x".repeat(217)}`; // "Harbourline Logistics' " is 23 characters
    expect(noticeLength(atLimit, "Harbourline Logistics")).toBe(240);
    expect(noticeLength(`${atLimit}x`, "Harbourline Logistics")).toBe(241);
  });

  it("knows the API's reasons for refusing a wording", () => {
    for (const message of [
      "The notice must fit on one line.",
      "The notice can be up to 240 characters.",
      "Only {receptionist_name} and {organisation} can be filled in.",
      "The notice must say the caller is speaking with an AI.",
      "The notice must say the call is transcribed or recorded.",
    ]) {
      expect(isNoticeProblem(message)).toBe(true);
    }
    expect(isNoticeProblem("pbx_port cannot be null")).toBe(false);
  });
});

describe("phone system wiring", () => {
  it("suggests names from the subdomain, when they fit", () => {
    expect(suggestedWiring("acme")).toEqual({ asterisk_trunk: "acme-pbx", asterisk_context: "from-acme" });
    const long = "a".repeat(63);
    expect(suggestedWiring(long)).toEqual({ asterisk_trunk: "", asterisk_context: "" });
  });

  it("knows which field a clash is about", () => {
    expect(wiringClashField("Another organisation already uses this trunk.")).toBe("asterisk_trunk");
    expect(wiringClashField("Another organisation already uses this route.")).toBe("asterisk_context");
    expect(wiringClashField("Subdomain already in use")).toBeNull();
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
