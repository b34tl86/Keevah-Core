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

describe("describeAttempt for a dial-out", () => {
  const dialOut = (over: Record<string, unknown>) =>
    attempt({ department: null, style: "cold", outcome: "put_through", dialled: "+971501234567", ...over });

  it("names the contact, the number as dialled in the UAE, and who asked", () => {
    expect(describeAttempt(dialOut({ contact: "Ahmed at Emaar", person: "John Smith" }))).toBe(
      "Dialled Ahmed at Emaar (050 123 4567) for John Smith",
    );
    // The list's shorter form reads the same.
    expect(describeAttempt(dialOut({ contact: "Ahmed at Emaar", person: "John Smith" }), { style: false })).toBe(
      "Dialled Ahmed at Emaar (050 123 4567) for John Smith",
    );
  });

  it("gives the number alone without a contact, and leaves out who without a person", () => {
    expect(describeAttempt(dialOut({ person: "John Smith" }))).toBe("Dialled 050 123 4567 for John Smith");
    expect(describeAttempt(dialOut({ contact: "Ahmed at Emaar", person: null }))).toBe("Dialled Ahmed at Emaar (050 123 4567)");
    expect(describeAttempt(dialOut({ person: null }))).toBe("Dialled 050 123 4567");
  });

  it("groups a landline by its area code", () => {
    expect(describeAttempt(dialOut({ dialled: "+97142345678", person: "John Smith" }))).toBe("Dialled 04 234 5678 for John Smith");
  });
});
