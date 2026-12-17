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
    expect(rowTitle("slot:cod_certificate", "cod_certificate")).toBe("규칙 없음: cod_certificate");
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
});
