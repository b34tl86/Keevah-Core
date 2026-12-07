import { describe, expect, it } from "vitest";
import { callBackNumber } from "./call-back";

describe("callBackNumber", () => {
  it("prefers the callback number", () => {
    expect(callBackNumber({ callback_number: "+971 50 412 8890", caller_id: "+971501111111" })).toBe("+971504128890");
  });
  it("falls back to the caller ID when the callback isn't a number", () => {
    expect(callBackNumber({ callback_number: "ask for Sam, after 5", caller_id: "+971501111111" })).toBe("+971501111111");
    expect(callBackNumber({ callback_number: null, caller_id: "+971501111111" })).toBe("+971501111111");
    expect(callBackNumber({ callback_number: "", caller_id: "0501111111" })).toBe("0501111111");
  });
  it("is null when both are withheld", () => {
    expect(callBackNumber({ callback_number: null, caller_id: null })).toBeNull();
    expect(callBackNumber({ callback_number: "", caller_id: "" })).toBeNull();
    expect(callBackNumber({ callback_number: null, caller_id: "anonymous" })).toBeNull();
  });
});
