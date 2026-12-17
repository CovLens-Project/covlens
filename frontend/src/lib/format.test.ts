import { describe, expect, it } from "vitest";
import { formatNumber } from "./format";

describe("formatNumber", () => {
  it("groups thousands and keeps the sign and the server's decimals", () => {
    expect(formatNumber(823480)).toBe("823,480");
    expect(formatNumber(-1017380)).toBe("-1,017,380");
    expect(formatNumber(588.2)).toBe("588.2");
    expect(formatNumber(152)).toBe("152");
  });
});
