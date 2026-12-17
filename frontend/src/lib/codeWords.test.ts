import { describe, expect, it } from "vitest";
import { readableCodes } from "./codeWords";

describe("readableCodes", () => {
  it("names calc values, formula outputs and metrics, keeping unknown words", () => {
    expect(readableCodes("기준값(vl.target_gap.gap_mwh -821022 MWh 산출 근거)")).toBe("기준값(목표 대비 차이 -821022 MWh 산출 근거)");
    expect(readableCodes("factor_breakdown의 model_assumption 613620.0 MWh")).toBe("괴리 요인 분해의 모델 가정 요인 613620.0 MWh");
    expect(readableCodes("지연(at.cod_delay_days.delay_days 152)")).toBe("지연(지연 일수 152)");
    expect(readableCodes("unknown_code 그대로")).toBe("unknown_code 그대로");
  });
  it("drops a code in brackets right after its own name", () => {
    expect(readableCodes("계약 COD(contract_cod)와 모델 예정 COD(planned_cod)")).toBe("계약 COD와 모델 예정 COD");
  });
});
