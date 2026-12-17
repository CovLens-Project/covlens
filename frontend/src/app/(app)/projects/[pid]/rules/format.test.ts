import { describe, expect, it } from "vitest";
import { formatThreshold } from "./format";

describe("formatThreshold", () => {
  it("shows value and unit, then the other keys, and leaves out null or missing ones", () => {
    expect(formatThreshold({ value: 0.9, unit: "ratio" })).toContain("0.9");
    expect(formatThreshold({ value: 90, upper: null, lower: undefined })).toBe("90");
    expect(formatThreshold({ upper: null })).toBe("");
    expect(formatThreshold({ value: null, lower: 1 })).toBe("lower=1");
  });
});
