import { describe, expect, it } from "vitest";
import { formatNumber, groupDecimal } from "./format";

describe("formatNumber", () => {
  it("groups thousands and keeps the sign and the server's decimals", () => {
    expect(formatNumber(823480)).toBe("823,480");
    expect(formatNumber(-1017380)).toBe("-1,017,380");
    expect(formatNumber(588.2)).toBe("588.2");
    expect(formatNumber(152)).toBe("152");
  });
});

describe("groupDecimal", () => {
  it("adds commas to the integer part only and keeps the string otherwise", () => {
    expect(groupDecimal("1234567.5000")).toBe("1,234,567.5000");
    expect(groupDecimal("-9876543")).toBe("-9,876,543");
    expect(groupDecimal("999")).toBe("999");
    expect(groupDecimal("12345678901234567890.5")).toBe("12,345,678,901,234,567,890.5");
    expect(groupDecimal(4320)).toBe("4,320");
    expect(groupDecimal(null)).toBe("-");
    expect(groupDecimal(undefined)).toBe("-");
    expect(groupDecimal("0.12345")).toBe("0.12345");
    expect(groupDecimal("n/a")).toBe("n/a");
  });
});
