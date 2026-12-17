import { LABELS_KO } from "@covlens/contracts";
import { describe, expect, it } from "vitest";
import { watchlistReason } from "./watchlist";

const L = LABELS_KO;

describe("watchlistReason", () => {
  it("turns the stored verdict and reason codes into labels", () => {
    expect(watchlistReason("caution: MARGIN_BELOW_THRESHOLD, INTERPRETATION_UNRESOLVED")).toBe(`${L.verdict.caution}: ${L.reason_code.MARGIN_BELOW_THRESHOLD} · ${L.reason_code.INTERPRETATION_UNRESOLVED}`);
    expect(watchlistReason("undeterminable")).toBe(L.verdict.undeterminable);
  });

  it("leaves text it does not recognise as it is", () => {
    expect(watchlistReason("가용률이 기준에 근접합니다")).toBe("가용률이 기준에 근접합니다");
    expect(watchlistReason("caution: SOME_NEW_CODE")).toBe(`${L.verdict.caution}: SOME_NEW_CODE`);
  });
});
