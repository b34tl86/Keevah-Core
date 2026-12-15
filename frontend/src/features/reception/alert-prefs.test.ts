import { beforeEach, describe, expect, it } from "vitest";
import { defaultPrefs, inQuietHours, savePrefs } from "./alert-prefs";
import type { AlertPrefs } from "./alert-prefs";
import type { Me } from "@/types/api";

const me = (role: string) => ({ id: 9, active: { role } }) as unknown as Pick<Me, "id" | "active">;
const base: AlertPrefs = { ...defaultPrefs(me("admin")), quiet: true, quietFrom: "18:00", quietTo: "08:00" };
const at = (hhmm: string) => Date.parse(`2026-12-15T${hhmm}:00Z`);

describe("alert defaults", () => {
  beforeEach(() => localStorage.clear());

  it("a receptionist starts with the chime on; nobody starts with notifications on", () => {
    expect(defaultPrefs(me("receptionist")).chime).toBe(true);
    expect(defaultPrefs(me("admin")).chime).toBe(false);
    expect(defaultPrefs(me("receptionist")).notify).toBe(false);
    expect(defaultPrefs(me("admin")).title).toBe(true);
  });

  it("keeps each person's choices apart", () => {
    savePrefs(me("admin"), { ...base, chime: true });
    expect(JSON.parse(localStorage.getItem("keevah.alerts.9")!).chime).toBe(true);
    expect(localStorage.getItem("keevah.alerts.10")).toBeNull();
  });
});

describe("quiet hours", () => {
  it("are off unless switched on", () => {
    expect(inQuietHours({ ...base, quiet: false }, "UTC", at("23:00"))).toBe(false);
  });

  it("run over midnight when the end is before the start", () => {
    expect([at("17:59"), at("18:00"), at("23:30"), at("03:00"), at("07:59"), at("08:00")].map((t) => inQuietHours(base, "UTC", t))).toEqual([
      false, true, true, true, true, false,
    ]);
  });

  it("run within a day otherwise, and follow the organisation's clock", () => {
    const lunch = { ...base, quietFrom: "12:00", quietTo: "13:00" };
    expect(inQuietHours(lunch, "UTC", at("12:30"))).toBe(true);
    expect(inQuietHours(lunch, "UTC", at("13:00"))).toBe(false);
    expect(inQuietHours(lunch, "Asia/Dubai", at("08:30"))).toBe(true); // 12:30 in Dubai
  });

  it("a range that starts and ends together is no range", () => {
    expect(inQuietHours({ ...base, quietFrom: "09:00", quietTo: "09:00" }, "UTC", at("09:00"))).toBe(false);
  });
});
