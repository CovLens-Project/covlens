import { describe, expect, it } from "vitest";
import { bucketAggregateFor } from "./actualUnits";

describe("bucketAggregateFor", () => {
  it("sums energy units", () => {
    for (const unit of ["MWh", "kWh", "GWh", "TWh", "Wh", "mwh"]) expect(bucketAggregateFor(unit)).toBe("sum");
  });
  it("averages ratios, prices and unknown units", () => {
    for (const unit of ["%", "GBP/MWh", "h", "MW", "", null, undefined]) expect(bucketAggregateFor(unit)).toBe("mean");
  });
});
