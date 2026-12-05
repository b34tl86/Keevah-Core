import { describe, expect, it } from "vitest";
import type { LiveCall } from "@/types/api";
import { pickCall } from "./pick-call";

const call = (uuid: string, started_at: string, needs_attention = false): LiveCall => ({
  call_uuid: uuid,
  tenant_id: 7,
  started_at,
  needs_attention,
});

describe("pickCall", () => {
  it("prefers a waiting call over older calls", () => {
    const calls = [call("old", "2026-12-05T10:00:00"), call("wait", "2026-12-05T10:05:00", true), call("old2", "2026-12-05T10:01:00")];
    expect(pickCall(calls)?.call_uuid).toBe("wait");
  });
  it("takes the earlier of two waiting calls", () => {
    const calls = [call("b", "2026-12-05T10:05:00", true), call("a", "2026-12-05T10:02:00", true)];
    expect(pickCall(calls)?.call_uuid).toBe("a");
  });
  it("takes the earliest call when none is waiting", () => {
    expect(pickCall([call("b", "2026-12-05T10:05:00"), call("a", "2026-12-05T10:02:00")])?.call_uuid).toBe("a");
  });
  it("is null with no calls", () => {
    expect(pickCall([])).toBeNull();
  });
});
