import { describe, expect, it } from "vitest";
import type { TransferAttempt } from "@/types/api";
import { describeAttempt } from "./transfers";

const attempt = (over: Record<string, unknown>) => ({ department: "sales", style: "warm", outcome: "accepted", ...over }) as unknown as TransferAttempt;

describe("describeAttempt", () => {
  it("reads just the department when the outcome is missing or unknown-and-empty", () => {
    expect(describeAttempt(attempt({ outcome: undefined }))).toBe("Sales");
    expect(describeAttempt(attempt({ outcome: null }))).toBe("Sales");
    expect(describeAttempt(attempt({ outcome: "" }))).toBe("Sales");
  });

  it("leaves out a style it doesn't know", () => {
    expect(describeAttempt(attempt({ style: "hot", outcome: "accepted" }))).toBe("Put through to Sales · accepted");
    expect(describeAttempt(attempt({ style: undefined, outcome: "put_through" }))).toBe("Put through to Sales");
  });

  it("still says known styles and outcomes", () => {
    expect(describeAttempt(attempt({}))).toBe("Put through to Sales · warm · accepted");
    expect(describeAttempt(attempt({ outcome: "declined" }))).toBe("Sales didn't take it");
  });
});
