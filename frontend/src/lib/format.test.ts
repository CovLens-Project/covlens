import { describe, expect, it } from "vitest";
import { folderName, formatNumber, groupDecimal, formatShortDateTime, joinMeta, keyName, metricName, periodText } from "./format";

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

describe("periodText", () => {
  it("prefers the label, falls back to start ~ end, and reads an ISO range as a range", () => {
    expect(periodText({ period_label: "2025/26 3분기", period_start: "2025-10-01", period_end: "2025-12-31" })).toBe("2025/26 3분기");
    expect(periodText({ period_label: null, period_start: "2025-10-01", period_end: "2025-12-31" })).toBe("2025-10-01 ~ 2025-12-31");
    expect(periodText({ period_label: "2025-04-01/2026-03-31" })).toBe("2025-04-01 ~ 2026-03-31");
    expect(periodText({ period_label: null })).toBeNull();
  });
});

describe("joinMeta", () => {
  it("drops empty parts so no empty piece is left between the dots", () => {
    expect(joinMeta(["가", "", null, undefined, "나"])).toBe("가 · 나");
  });
});

describe("formatShortDateTime", () => {
  it("reads a UTC instant in Korea time (UTC+9), across midnight too", () => {
    expect(formatShortDateTime("2026-12-17T02:31:00Z")).toBe("12-17 11:31");
    expect(formatShortDateTime("2026-12-17T16:05:00Z")).toBe("12-18 01:05");
  });
});

describe("metricName", () => {
  it("reads a known metric key in Korean and never shows an unknown key as code", () => {
    expect(metricName("availability_pct")).toBe("가용률");
    expect(metricName("outage_hours")).toBe("정전 시간");
    expect(metricName("never_seen_metric")).toBe("이름이 기록되지 않은 항목");
  });

  it("names an unknown key by the longest known key it starts with, and leaves typed text alone", () => {
    expect(metricName("availability_pct_never_seen")).toBe("가용률");
    expect(keyName("termination_event")).toBe("해지 사유");
    expect(keyName("모델 가정 가용률")).toBe("모델 가정 가용률");
  });
});

describe("folderName", () => {
  it("reads the seed folders in Korean and leaves a typed folder as typed", () => {
    expect(folderName("contract_regulatory")).toBe("계약 · 인허가");
    expect(folderName("operating_actuals")).toBe("운영 실적");
    expect(folderName("My notes")).toBe("My notes");
  });
});

describe("calcInputUnit", () => {
  it("prefers the record's unit, then the formula input's fixed unit, else nothing", async () => {
    const { calcInputUnit } = await import("./format");
    expect(calcInputUnit("rated_capacity_mw", "days")).toBe("일");
    expect(calcInputUnit("rated_capacity_mw", null)).toBe("MW");
    expect(calcInputUnit("minimum_ratio", undefined)).toBe("비율");
    expect(calcInputUnit("unknown_input", null)).toBe("");
  });
});
