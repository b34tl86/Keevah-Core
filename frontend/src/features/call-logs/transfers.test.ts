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

describe("describeAttempt for a person", () => {
  it("names the person, with their department when they have one", () => {
    expect(describeAttempt(attempt({ department: "billing", person: "John Smith" }))).toBe(
      "Put through to John Smith (Billing) · warm · accepted",
    );
    expect(describeAttempt(attempt({ department: "billing", person: "John Smith", outcome: "declined" }))).toBe(
      "John Smith (Billing) didn't take it",
    );
    expect(describeAttempt(attempt({ department: null, person: "Sam Lee", outcome: "no_answer" }))).toBe("Sam Lee no answer");
  });

  it("reads a department-only attempt as before", () => {
    expect(describeAttempt(attempt({ person: null }))).toBe("Put through to Sales · warm · accepted");
  });
});
