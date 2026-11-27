import { describe, expect, it } from "vitest";
import { cadenceText, DELIVERY_TEXT, FORMAT_TEXT, nextRunText, PAUSE_TEXT, REASON_TEXT } from "./words";
import type { PauseReason } from "./types";

const base = { at: "08:00", weekday: 0, monthday: 1 };

describe("cadenceText", () => {
  it("words a daily, weekly and monthly schedule", () => {
    expect(cadenceText({ ...base, every: "day" })).toBe("Daily at 08:00");
    expect(cadenceText({ ...base, every: "week", weekday: 0 })).toBe("Weekly on Monday at 08:00");
    expect(cadenceText({ ...base, every: "week", weekday: 6 })).toBe("Weekly on Sunday at 08:00");
    expect(cadenceText({ ...base, every: "month", monthday: 28 })).toBe("Monthly on day 28 at 08:00");
  });
});

describe("PAUSE_TEXT", () => {
  const reasons: PauseReason[] = [
    "by_owner", "owner_access", "template_hidden", "template_changed", "missing_department",
    "unreadable", "range", "failures", "no_recipients",
  ];
  it("has words for each of the nine reasons", () => {
    for (const reason of reasons) expect(PAUSE_TEXT[reason]).toBeTruthy();
    expect(Object.keys(PAUSE_TEXT)).toHaveLength(9);
    expect(PAUSE_TEXT.by_owner).toBe("Paused");
    expect(PAUSE_TEXT.failures).toBe("Paused after 3 failed sends in a row");
  });
  it("labels every pause code as a run reason too, and the skip and run codes", () => {
    for (const reason of reasons) expect(REASON_TEXT[reason]).toBeTruthy();
    // Every code backend/services/reports/schedules.py writes: run reasons, SKIP_REASONS, and the downgrades
    const others = [
      "organisation_off", "interrupted", "no_server", "no_tls",
      "inactive", "no_access", "no_reports_view", "template_not_shared", "erased_during_build", "send_failed", "no_calls_view", "preparing",
      "no_export", "domain", "too_large",
    ];
    for (const code of others) expect(REASON_TEXT[code], code).toBeTruthy();
  });
});

describe("other words", () => {
  it("says caller data was erased the way the activity log does", () => {
    expect(REASON_TEXT.erased_during_build).toBe("Caller data was erased while the report was being made");
  });

  it("words the caller-report skip reasons", () => {
    expect(REASON_TEXT.no_calls_view).toBe("They can't view call logs any more");
    expect(REASON_TEXT.preparing).toBe("Caller numbers were still being prepared");
  });

  it("names deliveries and formats", () => {
    expect(DELIVERY_TEXT.link).toBeTruthy();
    expect(DELIVERY_TEXT.attachment).toBeTruthy();
    expect(Object.keys(FORMAT_TEXT).sort()).toEqual(["csv", "pdf", "xlsx"]);
  });
});

describe("nextRunText", () => {
  it("shows the next run in the organisation's zone", () => {
    expect(nextRunText("2026-11-30T04:00:00", "Asia/Dubai")).toBe("Next: Mon 30 Nov, 08:00");
  });
  it("treats a stamp with a zone suffix the same way", () => {
    expect(nextRunText("2026-11-30T04:00:00Z", "Asia/Dubai")).toBe("Next: Mon 30 Nov, 08:00");
  });
});
