import { describe, expect, it } from "vitest";
import type { LiveCall } from "@/types/api";
import { receptionOrder, waitLevel, waitSeconds } from "./wait";

const NOW = Date.parse("2026-12-15T10:00:00Z");
const ago = (s: number) => new Date(NOW - s * 1000).toISOString();
const call = (id: string, extra: Partial<LiveCall> = {}): LiveCall => ({
  call_uuid: id,
  tenant_id: 1,
  status: "in_progress",
  started_at: ago(300),
  ...extra,
});

describe("waiting", () => {
  it("counts from when the caller started waiting, and not at all when they aren't", () => {
    expect(waitSeconds(call("a", { waiting_since: ago(41) }), NOW)).toBe(41);
    expect(waitSeconds(call("a"), NOW)).toBeNull();
  });

  it("turns amber at 30 s and red at 60 s unless the organisation chose other times", () => {
    const w = (s: number, extra: Partial<LiveCall> = {}) => {
      const c = call("a", { waiting_since: ago(s), ...extra });
      return waitLevel(c, waitSeconds(c, NOW));
    };
    expect([w(29), w(30), w(59), w(60)]).toEqual(["none", "amber", "amber", "red"]);
    expect([w(19, { wait_amber_seconds: 20, wait_red_seconds: 45 }), w(20, { wait_amber_seconds: 20, wait_red_seconds: 45 }), w(45, { wait_amber_seconds: 20, wait_red_seconds: 45 })]).toEqual(["none", "amber", "red"]);
  });

  it("never lets red come before amber, even from bad data", () => {
    const c = call("a", { waiting_since: ago(40), wait_amber_seconds: 50, wait_red_seconds: 10 });
    expect(waitLevel(c, 40)).toBe("none");
    expect(waitLevel(c, 50)).toBe("amber");
  });

  it("a caller who isn't waiting is never amber or red", () => {
    expect(waitLevel(call("a"), null)).toBe("none");
  });
});

describe("the order calls are listed in", () => {
  it("puts needs attention first, then the longest wait, then the rest in the order they rang", () => {
    const calls = [
      call("late", { started_at: ago(10) }),
      call("early", { started_at: ago(200) }),
      call("waited-short", { waiting_since: ago(15) }),
      call("waited-long", { waiting_since: ago(70) }),
      call("upset", { needs_attention: true }),
    ];
    expect(receptionOrder(calls, NOW).map((c) => c.call_uuid)).toEqual([
      "upset",
      "waited-long",
      "waited-short",
      "early",
      "late",
    ]);
  });

  it("puts a call with no start time last of its kind and doesn't change the list it was given", () => {
    const calls = [call("unknown", { started_at: null }), call("known")];
    expect(receptionOrder(calls, NOW).map((c) => c.call_uuid)).toEqual(["known", "unknown"]);
    expect(calls[0]!.call_uuid).toBe("unknown");
  });
});
