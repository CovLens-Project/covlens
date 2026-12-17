import { describe, expect, it } from "vitest";
import { eventLabel } from "../lib/audit";
import { mappingNoteText } from "./(app)/projects/[pid]/rules/mappingNote";
import { modelLabel, targetLabel } from "./(app)/runs/[rid]/audit/AuditScreen";

const noCode = (text: string) => expect(text).not.toMatch(/[a-z]+_[a-z]+|[a-z]+:[a-z]/);

describe("mapping check notes", () => {
  it("reads each stored check code as a sentence", () => {
    expect(mappingNoteText("unit_match:date")).toBe("단위 일치(날짜)");
    expect(mappingNoteText("unverifiable:unit_unknown")).toBe("단위를 알 수 없어 확인하지 못했습니다");
    const mixed = mappingNoteText("unit_mismatch:expected=percent,found=ratio,scale_100x; period_axis_mismatch:target=2025,source=2024; something_new:x");
    expect(mixed).toContain("기대 %, 실제 비율");
    expect(mixed).toContain("100배 차이");
    expect(mixed).toContain("대상 2025, 참조 2024");
    noCode(mixed);
  });
});

describe("history and audit names", () => {
  it("names review decisions, publications and approvals", () => {
    for (const code of ["review.approve", "review.reject_run", "report.published", "rule.approved", "mapping.revoked"]) noCode(eventLabel(code));
    expect(eventLabel("report.published")).toBe("보고서 발행");
  });

  it("shows the model's name and a short id or a Korean key as the target", () => {
    expect(modelLabel("claude-haiku-5-5")).toBe("Claude Haiku 5.5");
    expect(modelLabel("claude-sonnet-5")).toBe("Claude Sonnet 5");
    expect(targetLabel("change_in_law")).toBe("법 변경 조항");
    expect(targetLabel("43a8d62e-2b2d-4537-bd45-aaf8843c5818")).toBe("#43a8d62e");
  });
});

describe("calc output units", () => {
  it("puts the unit its name gives after each number", async () => {
    const { withNameUnit } = await import("../lib/format");
    expect(withNameUnit("117,880", "margin_mwh")).toBe("117,880 MWh");
    expect(withNameUnit("84.2", "full_outage_hours")).toBe("84.2시간");
    expect(withNameUnit("80.96", "availability_pct")).toBe("80.96%");
    expect(withNameUnit("0.809605", "availability_ratio")).toBe("0.809605");
    expect(withNameUnit("-", "margin_mwh")).toBe("-");
  });
});
