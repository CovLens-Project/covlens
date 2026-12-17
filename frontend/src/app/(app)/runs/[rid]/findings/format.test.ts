import { describe, expect, it } from "vitest";
import { show, valueShower } from "./format";

// The real COD finding: the compliance block holds the delay and its negated margin; the detail's calc list may lack the delay record.
const codWithoutCalcs = { calcs: [], compliance: { value: 152, threshold: 0, margin: { value: -152, unit: "days" } } };

describe("valueShower for a COD item without calc records", () => {
  it("puts the day unit on the delay the margin names", () => {
    expect(valueShower(codWithoutCalcs)(152)).toBe("152일");
  });
  it("leaves an ordinary number alone when no margin says it is days", () => {
    expect(valueShower({ calcs: [], compliance: { value: 88, threshold: 87, margin: { value: 823480, unit: "MWh" } } })(88)).toBe("88");
    expect(show(1234567)).toBe("1,234,567");
  });
});
