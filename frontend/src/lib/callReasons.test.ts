import { callReasonLabel } from "./callReasons";

describe("callReasonLabel", () => {
  it("names the reasons the receptionist records, in British English", () => {
    expect(callReasonLabel("billing_inquiry")).toBe("Billing question");
    expect(callReasonLabel("support_request")).toBe("Support");
    expect(callReasonLabel("general")).toBe("General enquiry");
    expect(callReasonLabel("other")).toBe("Something else");
    expect(callReasonLabel("none")).toBe("No reason recorded");
  });

  it("humanises a reason it has no label for, as before", () => {
    expect(callReasonLabel("callback_request")).toBe("Callback request");
    expect(callReasonLabel("billing_dispute")).toBe("Billing dispute");
  });
});
