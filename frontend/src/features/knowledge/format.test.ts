import { pickSalesDepartment, salesAdvice, salesRule } from "./format";

describe("pickSalesDepartment", () => {
  it("finds nothing when no department is about sales", () => {
    expect(pickSalesDepartment({})).toBeNull();
    expect(pickSalesDepartment({ billing: "1001", support: "1002" })).toBeNull();
  });

  it("matches the name exactly, ignoring case and spaces", () => {
    expect(pickSalesDepartment({ support: "1", " SALES ": "2" })).toBe(" SALES ");
  });

  it("prefers Sales over After-sales", () => {
    expect(pickSalesDepartment({ "After-sales": "1", Sales: "2" })).toBe("Sales");
  });

  it("takes a whole word over a mere containing", () => {
    expect(pickSalesDepartment({ Salesforce: "1", "Sales & Marketing": "2" })).toBe("Sales & Marketing");
  });

  it("falls back to a name that contains sales", () => {
    expect(pickSalesDepartment({ Presales: "1" })).toBe("Presales");
  });

  it("takes the first of equals in sorted order", () => {
    expect(pickSalesDepartment({ "Sales UK": "1", "Sales EU": "2" })).toBe("Sales EU");
  });
});

describe("sales wording", () => {
  const base = { department: "Sales", fallback: true, hours: true };
  it("names the department", () => {
    expect(salesAdvice(base)).toBe("A caller asking this would be offered Sales.");
    expect(salesRule(base)).toBe("A sales question it can't answer goes to Sales, or becomes a message outside opening hours.");
  });
  it("offers a colleague when there is no department", () => {
    const route = { ...base, department: null };
    expect(salesAdvice(route)).toBe("A caller asking this would be told they can press 0 for a colleague.");
    expect(salesRule(route)).toBe("A sales question it can't answer is offered a colleague (press 0), or a message outside opening hours.");
  });
  it("takes a message with neither", () => {
    const route = { department: null, fallback: false, hours: true };
    expect(salesAdvice(route)).toBe("A caller asking this would be offered to leave a message.");
    expect(salesRule(route)).toBe("A sales question it can't answer becomes a message.");
  });
  it("leaves out opening hours when none are set", () => {
    expect(salesRule({ ...base, hours: false })).toBe("A sales question it can't answer goes to Sales.");
    expect(salesRule({ department: null, fallback: true, hours: false })).toBe(
      "A sales question it can't answer is offered a colleague (press 0).",
    );
  });
});
