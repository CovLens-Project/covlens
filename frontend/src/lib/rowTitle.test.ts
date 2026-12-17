import { describe, expect, it } from "vitest";
import { rowTitle } from "./rowTitle";

describe("rowTitle", () => {
  it("names a cross-reference row by its clause", () => {
    expect(rowTitle("xref:7.1(d)", "xref:7.1(d)")).toBe("교차참조 확인 7.1(d)");
  });
  it("uses the sub-item label when one exists, ahead of the parent's metric name", () => {
    expect(rowTitle("cod_obligation:contract_cod:at.cod_delay_days/delay_cause", "COD 지연")).toBe("지연 사유의 면책 해당 여부");
  });
  it("treats any other sub-key as an outage id", () => {
    expect(rowTitle("cod_obligation:x:vl.cod_delay_days/OUT-2025-03", "COD 지연")).toBe("정전 OUT-2025-03 제외 여부");
  });
  it("names a slot row without a rule", () => {
    expect(rowTitle("slot:cod_certificate", "cod_certificate")).toBe("규칙 없음: 상업운전일(COD)");
    expect(rowTitle("slot:change_in_law", "change_in_law")).toBe("규칙 없음: 법 변경 조항");
  });
  it("keeps the given title for an ordinary row", () => {
    expect(rowTitle("cod_obligation:x:at.cod_delay_days", "COD 지연")).toBe("COD 지연");
  });
  it("reads a stored clause-type key from an older run as the clause type's name", () => {
    expect(rowTitle("change_in_law::none", "change_in_law::none")).toBe("법 변경 조항");
  });
  it("gives a key the dictionary does not know a plain sentence instead of the code", () => {
    expect(rowTitle("unheard_of::x", "unheard_of::x")).toBe("이름이 기록되지 않은 항목");
  });
  it("leaves a name a person can read alone", () => {
    expect(rowTitle("availability_pct", "송전선 가용률 87% 이상")).toBe("송전선 가용률 87% 이상");
  });
  it("names a row the server could only key by its slot and metric", () => {
    expect(rowTitle("change_in_law::none", "change_in_law::none")).toBe("법 변경 조항");
    expect(rowTitle("cure_period:termination_right_date:none", "cure_period:termination_right_date:none")).toBe("치유 기간 · 해지 요청 가능일");
    expect(rowTitle("availability_minimum:availability_pct:vl.margin_to_min", "availability_minimum:availability_pct:vl.margin_to_min")).toBe("송전선 가용률 · 최소 가용률 · 가용률");
  });
});
