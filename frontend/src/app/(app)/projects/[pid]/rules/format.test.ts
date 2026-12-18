import { describe, expect, it } from "vitest";
import { formatCondition, formatThreshold } from "./format";

describe("formatThreshold", () => {
  it("shows value and unit, then the other values without their keys, and leaves out null or missing ones", () => {
    expect(formatThreshold({ value: 0.9, unit: "ratio" })).toContain("0.9");
    expect(formatThreshold({ value: 90, upper: null, lower: undefined })).toBe("90");
    expect(formatThreshold({ upper: null })).toBe("");
    expect(formatThreshold({ value: null, lower: 1 })).toBe("1");
  });
});

describe("formatThreshold units", () => {
  it("sticks % and Korean units to the number and keeps a space before a symbol unit", () => {
    expect(formatThreshold({ value: 87, unit: "%" })).toBe("87%");
    expect(formatThreshold({ value: 87, unit: "pct" })).toBe("87%");
    expect(formatThreshold({ value: 10, unit: "일" })).toBe("10일");
    expect(formatThreshold({ value: 10, unit: "days" })).toBe("10일");
    expect(formatThreshold({ value: 5, unit: "MWh" })).toBe("5 MWh");
  });
});

describe("formatThreshold when the value already carries its unit", () => {
  it("shows the unit once", () => {
    expect(formatThreshold({ value: "2%", unit: "%" })).toBe("2%");
    expect(formatCondition(">", formatThreshold({ value: "2%", unit: "pct" }))).toBe("2% 초과");
    expect(formatThreshold({ value: "10일", unit: "days" })).toBe("10일");
    expect(formatThreshold({ value: "5 MWh", unit: "MWh" })).toBe("5 MWh");
  });

  it("adds no unit after wording with no figure", () => {
    expect(formatThreshold({ value: "£xxx.xm", unit: "£m" })).toBe("£xxx.xm");
    expect(formatThreshold({ value: "annual", unit: "annual reports" })).toBe("annual");
  });
});

describe("formatCondition", () => {
  it("reads the comparator as words, and leaves only the value for ==", () => {
    expect(formatCondition(">=", "87%")).toBe("87% 이상");
    expect(formatCondition("<=", "10일")).toBe("10일 이하");
    expect(formatCondition(">", "5")).toBe("5 초과");
    expect(formatCondition("<", "5")).toBe("5 미만");
    expect(formatCondition("==", "2030-05-16")).toBe("2030-05-16");
    expect(formatCondition("~", "5")).toBe("~ 5");
  });

  it("reads a range and a deadline without their codes", () => {
    expect(formatCondition("between", formatThreshold({ value: "80", upper: "90", unit: "%" }))).toBe("80 ~ 90% 범위");
    expect(formatCondition("by_date", formatThreshold({ value: "2019-06-30", unit: "date" }))).toBe("2019-06-30까지");
  });
});
