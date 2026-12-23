import { withCaps } from "@/test/caps";
import { makeMe, makeTenant } from "@/test/render";
import { canOpenFormPage } from "./pages";
import {
  buildPayload,
  canEditField,
  FIELD_SECTIONS,
  canUseSection,
  clearDepartment,
  departmentChoices,
  followDepartmentRename,
  isBlankStaffRow,
  SECTIONS,
  pageOfField,
  staffList,
  ASK_ON_COLD,
  askInColdDepartment,
  NOTES_NEED_EMAIL,
  staffProblemPath,
  staffRow,
  type StaffRow,
  DEFAULT_NOTICE_TEMPLATE,
  departmentProblemPath,
  type DepartmentRow,
  NOTICE_NAME_LENGTH,
  isNoticeProblem,
  makeSchema,
  noticeLength,
  normaliseDepartmentName,
  parsePrefixes,
  resolveServerErrors,
  staffWarnings,
  suggestedWiring,
  valuesFrom,
  visibleSections,
  wiringClashField,
  type SettingsValues,
} from "./settings-form";

const values = (overrides: Partial<SettingsValues> = {}): SettingsValues => ({ ...valuesFrom(makeTenant()), ...overrides });
/** A department row as a new one starts: warm, ringing its own extension. */
const dept = (name: string, extension: string, options: Partial<DepartmentRow> = {}): DepartmentRow => ({
  name,
  extension,
  transfer: "warm",
  ring: "department",
  hours_mode: "office",
  after_hours_reasons: "",
  backup_number: "",
  ...options,
});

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

  it("gives every department its options, and the defaults to one with none saved", () => {
    const tenant = makeTenant({
      department_options: {
        support: { transfer: "cold", ring: "fallback" },
        ghost: { transfer: "cold" },
      },
    });
    expect(valuesFrom(tenant).departments).toEqual([
      dept("billing", "1001"),
      dept("support", "1002", { transfer: "cold", ring: "fallback" }),
    ]);
    expect(valuesFrom(makeTenant({ department_options: undefined })).departments).toEqual([
      dept("billing", "1001"),
      dept("support", "1002"),
    ]);
  });
});

describe("visibleSections", () => {
  it("gives a Manager only Departments, the fallback, the staff directory and Opening hours", () =>
    expect(visibleSections(makeMe("manager")).map((s) => s.id)).toEqual(["hours", "departments", "fallback", "staff", "staff-recognition"]));

  it("gives Staff nothing and an Owner every card", () => {
    expect(visibleSections(makeMe("staff"))).toEqual([]);
    expect(visibleSections(makeMe("owner"))).toHaveLength(20);
  });
});

const ADMIN = makeMe("admin");
const OPERATOR = makeMe("super_admin");

describe("buildPayload", () => {
  it("sends only what the person can edit", () => {
    expect(Object.keys(buildPayload(values(), makeMe("manager"), makeTenant())).sort()).toEqual([
      "ai_fallback_extension",
      "allow_live_transfer",
      "department_extensions",
      "department_options",
      "opening_hours",
      "press_zero_enabled",
      "staff_directory",
      "staff_extension_length",
      "staff_match_caller_name",
      "staff_strip_prefixes",
    ]);
  });

  it("sends who calls can be emailed to only when it changed from what the form loaded", () => {
    // An older tab saving another page mustn't put back the choice it loaded.
    expect("staff_share_mode" in buildPayload(values(), ADMIN, makeTenant({ staff_share_mode: "domains" }))).toBe(false);
    expect("staff_share_mode" in buildPayload(values({ staff_share_mode: "off" }), ADMIN, makeTenant({ staff_share_mode: "off" }))).toBe(false);
    expect(buildPayload(values({ staff_share_mode: "anyone" }), ADMIN, makeTenant()).staff_share_mode).toBe("anyone");
    expect(buildPayload(values({ staff_share_mode: "domains" }), ADMIN, makeTenant({ staff_share_mode: "off" })).staff_share_mode).toBe("domains");
    // ...and only by someone who may change it.
    expect("staff_share_mode" in buildPayload(values({ staff_share_mode: "anyone" }), makeMe("manager"), makeTenant())).toBe(false);
  });

  it("sends the notice only with settings.ai_notice", () => {
    const changed = values({ ai_notice_template: "Hello from {organisation}." });
    expect(buildPayload(changed, makeMe("owner"), makeTenant()).ai_notice_template).toBe("Hello from {organisation}.");
    expect("ai_notice_template" in buildPayload(changed, makeMe("manager"), makeTenant())).toBe(false);
  });

  it("sends neither departments nor hours for a manager who sees only some departments", () => {
    const me = withCaps(makeMe("manager"), { remove: ["settings.departments", "settings.hours", "settings.staff"] });
    expect(buildPayload(values(), me, makeTenant())).toEqual({});
  });

  it("sends only PBX/AI fields for an admin and drops blank department rows", () => {
    const body = buildPayload(
      values({
        pbx_host: " 10.0.0.9 ",
        pbx_port: "7777",
        departments: [dept("Sales Team", " 1003 "), dept(" ", "")],
      }),
      ADMIN,
      makeTenant(),
    );
    expect(body).toEqual({
      pbx_host: "10.0.0.9",
      pbx_port: 7777,
      ami_username: "aiuser",
      ai_persona_prompt: "You are the receptionist for Acme Corp.",
      ai_voice: "Aoede",
      receptionist_name: "",
      ai_notice_enabled: true,
      noise_reduction: true,
      english_summaries: true,
      frustration_detection: true,
      frustration_action: "offer",
      time_zone: "UTC",
      opening_hours: null,
      retention_days: null,
      activity_view_days: 365,
      ring_seconds: 25,
      max_call_minutes: 30,
      silence_prompt_seconds: 15,
      silence_hangup_seconds: 30,
      wait_amber_seconds: 30,
      wait_red_seconds: 60,
      dial_out_enabled: false,
      allow_live_transfer: false,
      press_zero_enabled: false,
      return_calls_enabled: false,
      return_calls_window_hours: 48,
      meetings_enabled: false,
      meetings_max_people: 6,
      meetings_notes_minutes: 60,
      call_recording_enabled: false,
      call_recording_keep_days: null,
      call_recording_excluded_departments: [],
      call_recording_in_backups: true,
      ai_fallback_extension: "100",
      notification_email: null,
      email_trigger: "all",
      email_include_transcript: false,
      report_attachment_domains: [],
      department_extensions: { sales_team: "1003" },
      department_options: {},
      staff_directory: [],
      staff_extension_length: null,
      staff_strip_prefixes: [],
      staff_match_caller_name: false,
      waiting_audio: { default: { source: "tone", track: null, file_id: null, messages: [], message_every: 45 }, departments: {} },
    });
  });

  it("sends each department's options under its saved name, leaving out the ones left as they start", () => {
    const body = buildPayload(
      values({
        departments: [
          dept("Sales Team", "1003", { transfer: "cold" }),
          dept("billing", "1001"),
          dept("support", "1002", { ring: "fallback" }),
          dept("", "", { transfer: "cold" }),
        ],
      }),
      ADMIN,
      makeTenant(),
    );
    expect(body.department_extensions).toEqual({ sales_team: "1003", billing: "1001", support: "1002" });
    expect(body.department_options).toEqual({
      sales_team: { transfer: "cold", ring: "department" },
      support: { transfer: "warm", ring: "fallback" },
    });
  });

  it("adds the password only when one was typed, and the org fields only for super admins", () => {
    expect(buildPayload(values({ ami_password: "pw" }), ADMIN, makeTenant())).toMatchObject({ ami_password: "pw" });
    expect(buildPayload(values({ is_active: false }), OPERATOR, makeTenant())).toMatchObject({
      name: "Acme Corp",
      subdomain: "acme",
      is_active: false,
    });
  });

  it("sends the notice wording only when it changed, with empty as the standard wording", () => {
    const saved = makeTenant({ ai_notice_template: "Acme's AI line. Calls are recorded." });
    const from = (template: string) => buildPayload({ ...valuesFrom(saved), ai_notice_template: template }, ADMIN, saved);
    // A wording that no longer fits (say, after a rename) must not block saving everything else.
    expect(from("Acme's AI line. Calls are recorded.")).not.toHaveProperty("ai_notice_template");
    expect(from("  Acme's AI line. Calls are recorded. ")).not.toHaveProperty("ai_notice_template");
    expect(from("  ")).toMatchObject({ ai_notice_template: null });
    expect(from(" New AI words, recorded. ")).toMatchObject({ ai_notice_template: "New AI words, recorded." });
    expect(buildPayload(values({ ai_notice_template: "" }), ADMIN, makeTenant())).not.toHaveProperty("ai_notice_template");
  });

  it("sends the wiring for super admins only, with blank as none", () => {
    const changed = values({ asterisk_trunk: " globex-pbx ", asterisk_context: "" });
    expect(buildPayload(changed, OPERATOR, makeTenant())).toMatchObject({ asterisk_trunk: "globex-pbx", asterisk_context: null });
    expect(buildPayload(changed, ADMIN, makeTenant())).not.toHaveProperty("asterisk_trunk");
    expect(buildPayload(changed, ADMIN, makeTenant())).not.toHaveProperty("asterisk_context");
  });

  it("sends a wiring name only when it changed, so a save for another reason never touches it", () => {
    const wired = buildPayload(values({ asterisk_trunk: " acme-pbx " }), OPERATOR, makeTenant());
    expect(wired).not.toHaveProperty("asterisk_trunk");
    expect(wired).not.toHaveProperty("asterisk_context");

    const unwired = makeTenant({ asterisk_trunk: null, asterisk_context: null });
    const blank = buildPayload({ ...valuesFrom(unwired), receptionist_name: "Sarah" }, OPERATOR, unwired);
    expect(blank).not.toHaveProperty("asterisk_trunk");
    expect(blank).not.toHaveProperty("asterisk_context");
  });

  it("sends the AI's SIP login for super admins only: the extension when it changed, a password only when typed", () => {
    const saved = makeTenant({ sip_extension: "8000", has_sip_password: true });
    expect(buildPayload(valuesFrom(saved), OPERATOR, saved)).not.toHaveProperty("sip_extension");
    expect(buildPayload(valuesFrom(saved), OPERATOR, saved)).not.toHaveProperty("sip_password");

    const changed = { ...valuesFrom(saved), sip_extension: " 8100 ", sip_password: "Ext-pa$$" };
    expect(buildPayload(changed, OPERATOR, saved)).toMatchObject({ sip_extension: "8100", sip_password: "Ext-pa$$" });
    expect(buildPayload({ ...changed, sip_extension: "" }, OPERATOR, saved)).toMatchObject({ sip_extension: null });
    expect(buildPayload(changed, ADMIN, saved)).not.toHaveProperty("sip_extension");
    expect(buildPayload(changed, ADMIN, saved)).not.toHaveProperty("sip_password");
  });

  it("refuses a SIP password Asterisk couldn't hold", () => {
    const schema = makeSchema(true);
    const check = (sip_password: string) =>
      schema.safeParse({ ...valuesFrom(makeTenant()), sip_password }).error?.issues.some((i) => i.path[0] === "sip_password");
    expect(check("fine-pa$$word")).toBeFalsy();
    expect(check("semi;colon")).toBe(true);
    expect(check("has space")).toBe(true);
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

describe("report attachment domains", () => {
  it("shows the saved domains one per line", () => {
    expect(valuesFrom(makeTenant({ report_attachment_domains: ["example.com", "harbour.ae"] })).report_attachment_domains).toBe(
      "example.com\nharbour.ae",
    );
    expect(valuesFrom(makeTenant()).report_attachment_domains).toBe("");
  });

  it("sends a line each, leaving the tidying to the server, and nothing for someone who can't edit them", () => {
    const typed = values({ report_attachment_domains: "Example.com\nharbour.ae\n\n" });
    expect(buildPayload(typed, makeMe("owner"), makeTenant()).report_attachment_domains).toEqual(["Example.com", "harbour.ae"]);
    expect("report_attachment_domains" in buildPayload(typed, makeMe("manager"), makeTenant())).toBe(false);
  });

  it("is for Owners and Admins only, even for a role that holds settings.reception", () => {
    const typed = values({ report_attachment_domains: "harbour.ae" });
    const custom = withCaps(makeMe("manager"), { add: ["settings.reception"] });
    expect(canUseSection(custom, "notifications")).toBe(true);
    expect(canUseSection(custom, "report-attachments")).toBe(false);
    expect(canUseSection(makeMe("admin"), "report-attachments")).toBe(true);
    expect(canUseSection(makeMe("super_admin"), "report-attachments")).toBe(true);
    expect("report_attachment_domains" in buildPayload(typed, custom, makeTenant())).toBe(false);
    expect(buildPayload(typed, makeMe("admin"), makeTenant()).report_attachment_domains).toEqual(["harbour.ae"]);
  });

  it("refuses what isn't a domain, in the server's words", () => {
    const problem = (text: string) =>
      makeSchema(false).safeParse(values({ report_attachment_domains: text })).error?.issues.map((i) => [i.path.join("."), i.message]);
    const message = "Enter domains like example.com, one per line.";
    expect(problem("not a domain")).toEqual([["report_attachment_domains", message]]);
    expect(problem("*.evil.com")).toEqual([["report_attachment_domains", message]]);
    expect(problem("a@b.com")).toEqual([["report_attachment_domains", message]]);
    expect(problem("Example.com\n@harbour.ae\n")).toBeUndefined();
    expect(problem("")).toBeUndefined();
    expect(problem(Array.from({ length: 21 }, (_, i) => `d${i}.example.com`).join("\n"))).toEqual([
      ["report_attachment_domains", "Up to 20 domains."],
    ]);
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
        dept("billing", "1001"),
        dept("Billing", "1002"),
        dept("", "1003"),
        dept("2nd_floor", ""),
        dept("", ""),
        dept("", "", { transfer: "cold" }),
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
    departments: [dept("", ""), dept("Sales Team", "12x")],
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

  it("puts a department's option errors on that row's field", () => {
    const { fields, other } = resolveServerErrors(
      {
        "department_options.sales_team.transfer": "bad choice",
        "department_options.sales_team.ring": "bad ring",
        "department_options.sales_team.[key]": "bad key",
        "department_options.ghost.transfer": "nope",
      },
      rows,
      false,
    );
    expect(fields).toEqual([
      { path: "departments.1.name", message: "bad key" },
      { path: "departments.1.ring", message: "bad ring" },
      { path: "departments.1.transfer", message: "bad choice" },
    ]);
    expect(other).toEqual(["Department ghost: nope"]);
  });
});

describe("departmentProblemPath", () => {
  // The API names no field for these (backend/schemas/tenant.py department_options_problem): find the row it means,
  // checking rows in the order they're sent, as the API does.
  const rows = values({
    departments: [
      dept("", "", { transfer: "cold" }),
      dept("billing", "1001"),
      dept("Sales Team", "1003", { transfer: "cold" }),
    ],
  });

  it("puts each message on the field it's about", () => {
    expect(departmentProblemPath("There's no department called sales_team.", rows)).toBe("departments.2.name");
  });

  it("returns null for any other message, or when no row fits", () => {
    expect(departmentProblemPath("pbx_port cannot be null", rows)).toBeNull();
    expect(departmentProblemPath("There's no department called ghost.", rows)).toBeNull();
  });
});

describe("staff", () => {
  const staff = (...rows: StaffRow[]) => values({ staff: rows });
  const schemaIssues = (input: SettingsValues) => {
    const result = makeSchema(false).safeParse(input);
    return result.success ? [] : result.error.issues.map((i) => [i.path.join("."), i.message]);
  };

  it("is the Staff directory page, after the departments it picks from", () => {
    const ids = SECTIONS.map((s) => s.id);
    expect(ids.indexOf("staff")).toBeGreaterThan(ids.indexOf("departments"));
    expect(SECTIONS.find((s) => s.id === "staff")).toMatchObject({ label: "Staff directory", page: "staff" });
    expect(pageOfField("staff.3.department")).toBe("staff");
  });

  it("maps no department to an empty choice and back to null", () => {
    const tenant = makeTenant({
      staff_directory: [
        { name: "John Smith", extension: "2001", department: null, email: null },
        { name: "Ann Lee", extension: "2002", department: "billing", email: null },
      ],
    });
    const form = valuesFrom(tenant);
    expect(form.staff).toEqual([
      { name: "John Smith", extension: "2001", department: "", email: "", send_notes: "never" },
      { name: "Ann Lee", extension: "2002", department: "billing", email: "", send_notes: "never" },
    ]);
    expect(buildPayload(form, ADMIN, tenant).staff_directory).toEqual(
      tenant.staff_directory.map((p) => ({ ...p, send_notes: "never" })),
    );
  });

  it("tolerates a tenant with no list", () => {
    const tenant = { ...makeTenant(), staff_directory: undefined } as unknown as Parameters<typeof valuesFrom>[0];
    expect(valuesFrom(tenant).staff).toEqual([]);
  });

  it("drops blank rows and tidies names when saving", () => {
    const form = staff(staffRow("  John   Smith ", " 2001 ", ""), staffRow(), staffRow("", "  ", ""));
    expect(isBlankStaffRow(staffRow("  ", " ", "billing"))).toBe(true);
    expect(buildPayload(form, ADMIN, makeTenant()).staff_directory).toEqual([
      { name: "John Smith", extension: "2001", department: null, email: null, send_notes: "never" },
    ]);
    expect(staffList(form.staff)).toHaveLength(1);
  });

  it("puts name and extension messages on the row", () => {
    expect(schemaIssues(staff(staffRow("", "2001")))).toEqual([["staff.0.name", "Enter the person's name."]]);
    expect(schemaIssues(staff(staffRow("1234", "2001")))).toEqual([["staff.0.name", "Use letters for the name."]]);
    expect(schemaIssues(staff(staffRow("A".repeat(51), "2001")))).toEqual([["staff.0.name", "Use up to 50 characters."]]);
    expect(schemaIssues(staff(staffRow("A".repeat(50), "2001")))).toEqual([]);
    expect(schemaIssues(staff(staffRow("Ann", "")))).toEqual([["staff.0.extension", "Enter an extension."]]);
    expect(schemaIssues(staff(staffRow("Ann", "20x1")))).toEqual([["staff.0.extension", "Use digits only, up to 15."]]);
    expect(schemaIssues(staff(staffRow("Zoë O'Neil-Smith Jr.", "2001")))).toEqual([]);
  });

  it("refuses a name twice, ignoring case and spaces, on the later row", () => {
    expect(schemaIssues(staff(staffRow("John Smith", "1"), staffRow("john  smith", "2")))).toEqual([
      ["staff.1.name", "There's already someone called john smith."],
    ]);
    expect(schemaIssues(staff(staffRow("Ann", "1"), staffRow("Ann Lee", "1")))).toEqual([]);
  });

  it("allows 200 people and no more", () => {
    const letters = (i: number) => String.fromCharCode(97 + (i % 26)) + String.fromCharCode(97 + Math.floor(i / 26));
    const many = (n: number) => staff(...Array.from({ length: n }, (_, i) => staffRow(`Person ${letters(i)}`, "1")));
    expect(schemaIssues(many(200))).toEqual([]);
    expect(schemaIssues(many(201))).toEqual([["staff", "Up to 200 people."]]);
  });

  const rows = [staffRow("Ann", "1", "billing"), staffRow("Bob", "2", "support"), staffRow("Cy", "3", "billing"), staffRow("Di", "4", "")];

  it("follows a department rename on its own rows only", () => {
    expect(followDepartmentRename(rows, "billing", "accounts").map((r) => r.department)).toEqual(["accounts", "support", "accounts", ""]);
  });

  it("clears a removed department from its rows only", () => {
    expect(clearDepartment(rows, "billing").map((r) => r.department)).toEqual(["", "support", "", ""]);
  });

  describe("server errors", () => {
    const form = staff(staffRow("John Smith", "1", "sales"), staffRow("Ann", "2", "billing"), staffRow("john smith", "3", "sales"));

    it("puts a duplicate on the later row's name", () => {
      const { fields } = resolveServerErrors({ staff_directory: "There's already someone called John Smith." }, form, false);
      expect(fields).toEqual([{ path: "staff.2.name", message: "There's already someone called John Smith." }]);
    });

    it("puts an unknown department on the first row in it", () => {
      const { fields } = resolveServerErrors({ staff_directory: "There's no department called sales." }, form, false);
      expect(fields).toEqual([{ path: "staff.0.department", message: "There's no department called sales." }]);
    });

    it("puts anything else on the section", () => {
      const { fields } = resolveServerErrors({ staff_directory: "Up to 200 people." }, form, false);
      expect(fields).toEqual([{ path: "staff", message: "Up to 200 people." }]);
      expect(resolveServerErrors({ "staff_directory.1.extension": "bad" }, form, false).fields[0]?.path).toBe("staff");
    });
  });
});

describe("staffProblemPath", () => {
  const form = values({
    staff: [staffRow("John Smith", "1", "sales"), staffRow("", "", "ghost"), staffRow("Ann", "2", "billing"), staffRow("john  smith", "3", "sales")],
  });

  it("finds the later row with that name", () => {
    expect(staffProblemPath("There's already someone called John Smith.", form)).toBe("staff.3.name");
  });

  it("finds the first row in that department, blank rows aside", () => {
    expect(staffProblemPath("There's no department called sales.", form)).toBe("staff.0.department");
    expect(staffProblemPath("There's no department called ghost.", form)).toBeNull();
  });

  it("is null when no row matches or the message is about something else", () => {
    expect(staffProblemPath("There's already someone called Zed.", form)).toBeNull();
    expect(staffProblemPath("Up to 200 people.", form)).toBeNull();
  });
});

describe("staff email", () => {
  const issues = (...rows: StaffRow[]) => {
    const result = makeSchema(false).safeParse(values({ staff: rows }));
    return result.success ? [] : result.error.issues.map((i) => [i.path.join("."), i.message]);
  };

  it("is optional, and a bad address or a long one is refused", () => {
    expect(issues(staffRow("Ann", "1", "", ""), staffRow("Bo", "2", "", "  "))).toEqual([]);
    expect(issues(staffRow("Ann", "1", "", "ann@example.com"))).toEqual([]);
    expect(issues(staffRow("Ann", "1", "", "nope"))).toEqual([["staff.0.email", "Enter a valid email address."]]);
    const long = `${"a".repeat(250)}@x.com`;
    expect(issues(staffRow("Ann", "1", "", long))).toEqual([["staff.0.email", "Use up to 254 characters."]]);
  });

  it("must be used by one person, in any case, naming the first", () => {
    expect(issues(staffRow("Ana", "1", "", "Ana@x.com"), staffRow("Bo", "2", "", " ana@X.com "))).toEqual([
      ["staff.1.email", "ana@X.com is already used by Ana."],
    ]);
  });

  it("is sent for every person, null when blank", () => {
    expect(staffList([staffRow("Ana", "1", "", " Ana@x.com "), staffRow("Bo", "2")]).map((p) => p.email)).toEqual(["Ana@x.com", null]);
  });

  it("puts the server's clash on the later row's email", () => {
    const form = values({
      staff: [staffRow("Ana", "1", "", "ana@x.com"), staffRow("Bo", "2", "", "Ana@x.com")],
    });
    expect(staffProblemPath("ana@x.com is already used by Ana.", form)).toBe("staff.1.email");
  });
});

describe("staff call notes (#74)", () => {
  const issues = (overrides: Partial<SettingsValues>) => {
    const result = makeSchema(false).safeParse(values(overrides));
    return result.success ? [] : result.error.issues.map((i) => [i.path.join("."), i.message]);
  };

  it("loads and sends each person's Send notes", () => {
    const tenant = makeTenant({
      staff_directory: [{ name: "Ana", extension: "1", department: null, email: "ana@x.com", send_notes: "ask" }],
    });
    const form = valuesFrom(tenant);
    expect(form.staff[0]?.send_notes).toBe("ask");
    expect(buildPayload(form, ADMIN, tenant).staff_directory).toEqual(tenant.staff_directory);
  });

  it("needs an email for Always and Ask", () => {
    expect(issues({ staff: [staffRow("Ana", "1", "", "", "always")] })).toEqual([["staff.0.email", NOTES_NEED_EMAIL]]);
    expect(issues({ staff: [staffRow("Ana", "1", "", " ", "ask")] })).toEqual([["staff.0.email", NOTES_NEED_EMAIL]]);
    expect(issues({ staff: [staffRow("Ana", "1", "", "", "never")] })).toEqual([]);
  });

  it("can't ask someone whose department puts calls straight through", () => {
    const departments = [dept("billing", "1001", { transfer: "cold" }), dept("support", "1002")];
    expect(issues({ departments, staff: [staffRow("Ana", "1", "billing", "ana@x.com", "ask")] })).toEqual([
      ["staff.0.send_notes", ASK_ON_COLD],
    ]);
    expect(issues({ departments, staff: [staffRow("Ana", "1", "support", "ana@x.com", "ask")] })).toEqual([]);
    expect(askInColdDepartment(departments, [staffRow("Bo", "2", "billing", "b@x.com", "always")])).toEqual([]);
  });

  it("puts the server's messages on the person's field", () => {
    const form = values({ staff: [staffRow("Ann", "1"), staffRow("John Smith", "2", "billing", "", "always")] });
    expect(staffProblemPath("Add an email for John Smith before sending them call notes.", form)).toBe("staff.1.email");
    expect(
      staffProblemPath(
        "John Smith can't be asked about notes: billing puts calls straight through, so nobody is asked. Choose Always or Never.",
        form,
      ),
    ).toBe("staff.1.send_notes");
  });
});

describe("departmentChoices", () => {
  it("offers each department as it will be saved, once, in list order, blank and invalid names aside", () => {
    const rows = [dept("Sales Team", "1"), dept("", ""), dept("billing", "2"), dept("2nd floor", "3"), dept("sales_team", "4"), dept("", "5")];
    expect(departmentChoices(rows)).toEqual(["sales_team", "billing"]);
  });
});

describe("staff recognition", () => {
  it("reads prefixes as digits, a comma between them, each once", () => {
    expect(parsePrefixes("9, +971 4-234 , (04) 234;9\n0")).toEqual(["9", "9714234", "04234", "0"]);
    expect(parsePrefixes(" , ")).toEqual([]);
  });

  it("warns about missing, badly formatted, wrong-length and shared extensions", () => {
    const rows = [
      staffRow("John Smith", "1023"),
      staffRow("Sam Lee", "1023"),
      staffRow("Ali Noor", ""),
      staffRow("Sara Khan", "10-24"),
      staffRow("Mo Ali", "102"),
      staffRow("", ""),
    ];
    expect(staffWarnings(rows, "").map((w) => w.kind)).toEqual(["missing", "format", "shared"]);
    expect(staffWarnings(rows, "4").map((w) => w.kind)).toEqual(["missing", "format", "length", "shared"]);
    expect(staffWarnings([staffRow("John Smith", "1023")], "4")).toEqual([]);
    // Each says which rows it's about, by position in the list given.
    expect(staffWarnings(rows, "").map((w) => w.rows)).toEqual([[2], [3], [0, 1]]);
  });

  it("loads and saves the recognition settings", () => {
    const tenant = makeTenant({ staff_extension_length: 4, staff_strip_prefixes: ["9", "9714234"], staff_match_caller_name: true });
    const form = valuesFrom(tenant);
    expect(form).toMatchObject({ staff_extension_length: "4", staff_strip_prefixes: "9, 9714234", staff_match_caller_name: true });
    expect(buildPayload({ ...form, staff_extension_length: "" }, makeMe("manager"), tenant)).toMatchObject({
      staff_extension_length: null,
      staff_strip_prefixes: ["9", "9714234"],
      staff_match_caller_name: true,
    });
  });
});

describe("return-call settings", () => {
  it("round-trips the return-call settings", () => {
    const tenant = makeTenant({ return_calls_enabled: true, return_calls_window_hours: 72 });
    const form = valuesFrom(tenant);
    expect(form).toMatchObject({ return_calls_enabled: true, return_calls_window_hours: "72" });
    expect(buildPayload(form, makeMe("admin"), tenant)).toMatchObject({ return_calls_enabled: true, return_calls_window_hours: 72 });
  });

  it("starts off, looking back 48 hours", () => {
    expect(valuesFrom(makeTenant())).toMatchObject({ return_calls_enabled: false, return_calls_window_hours: "48" });
  });

  it("maps both fields to the return-calls section and settings.reception", () => {
    expect(FIELD_SECTIONS.return_calls_enabled).toBe("return-calls");
    expect(FIELD_SECTIONS.return_calls_window_hours).toBe("return-calls");
    expect(SECTIONS.find((s) => s.id === "return-calls")).toMatchObject({ label: "Return calls", page: "call-timing", cap: "settings.reception" });
    const withoutReception = withCaps(makeMe("manager"), { remove: ["settings.reception"] });
    expect(canEditField(makeMe("admin"), "return_calls_enabled")).toBe(true);
    expect(canEditField(makeMe("admin"), "return_calls_window_hours")).toBe(true);
    expect(canEditField(withoutReception, "return_calls_enabled")).toBe(false);
    expect(canEditField(withoutReception, "return_calls_window_hours")).toBe(false);
  });
});

describe("settings.staff", () => {
  const clerk = withCaps(makeMe("receptionist"), { add: ["settings.staff"] });

  it("opens and edits only the staff list, without settings.view", () => {
    expect(canUseSection(clerk, "staff")).toBe(true);
    expect(canUseSection(clerk, "staff-recognition")).toBe(false);
    expect(canUseSection(clerk, "departments")).toBe(false);
    expect(canEditField(clerk, "staff_directory")).toBe(true);
    for (const field of ["department_extensions", "staff_extension_length", "staff_strip_prefixes", "ring_seconds"]) {
      expect(canEditField(clerk, field)).toBe(false);
    }
    expect(canOpenFormPage(clerk, "staff")).toBe(true);
    expect(canOpenFormPage(clerk, "departments")).toBe(false);
  });

  it("is not there without it, and Managers keep everything", () => {
    expect(canUseSection(makeMe("receptionist"), "staff")).toBe(false);
    expect(canEditField(makeMe("receptionist"), "staff_directory")).toBe(false);
    for (const role of ["manager", "admin", "owner"] as const) {
      expect(canUseSection(makeMe(role), "staff")).toBe(true);
      expect(canEditField(makeMe(role), "staff_directory")).toBe(true);
      expect(canUseSection(makeMe(role), "staff-recognition")).toBe(true);
    }
  });
});

describe("meetings settings", () => {
  it("round-trips the meetings settings", () => {
    const tenant = makeTenant({ meetings_enabled: true, meetings_max_people: 9 });
    const form = valuesFrom(tenant);
    expect(form).toMatchObject({ meetings_enabled: true, meetings_max_people: "9" });
    expect(buildPayload(form, makeMe("admin"), tenant)).toMatchObject({ meetings_enabled: true, meetings_max_people: 9 });
  });

  it("starts off, with six people", () => {
    expect(valuesFrom(makeTenant())).toMatchObject({ meetings_enabled: false, meetings_max_people: "6" });
  });

  it("maps both fields to the meetings section and settings.reception", () => {
    expect(FIELD_SECTIONS.meetings_enabled).toBe("meetings");
    expect(FIELD_SECTIONS.meetings_max_people).toBe("meetings");
    expect(SECTIONS.find((s) => s.id === "meetings")).toMatchObject({ label: "Meetings", page: "receptionist", cap: "settings.reception" });
    const withoutReception = withCaps(makeMe("manager"), { remove: ["settings.reception"] });
    expect(canEditField(makeMe("admin"), "meetings_enabled")).toBe(true);
    expect(canEditField(withoutReception, "meetings_max_people")).toBe(false);
  });
});
