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
});
