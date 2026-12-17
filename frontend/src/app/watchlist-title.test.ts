import { describe, expect, it } from "vitest";
import { watchTitle } from "./(app)/runs/[rid]/review/WatchlistTable";

const base = { finding_id: "30000000-0000-4000-8000-000000000001", reason: "undeterminable: INTERPRETATION_UNRESOLVED", recheck_date: null, verdict: "undeterminable" as const };

describe("watchlist row title", () => {
  it("names an xref row like the verdict table instead of showing its key", () => {
    const title = watchTitle({ ...base, title: "xref:7.1(d)", item_key: "xref:7.1(d)" });
    expect(title).not.toContain("xref:");
    expect(title).toContain("7.1(d)");
  });

  it("names a sub-row by its own key, not the parent metric", () => {
    expect(watchTitle({ ...base, title: "가용률", item_key: "availability/OUT-2025-03" })).toContain("OUT-2025-03");
  });

  it("keeps the metric title for a plain row and falls back to the reason without a title", () => {
    expect(watchTitle({ ...base, title: "가용률", item_key: "availability" })).toBe("가용률");
    expect(watchTitle({ ...base, title: null, item_key: null })).not.toBe("");
  });
});
