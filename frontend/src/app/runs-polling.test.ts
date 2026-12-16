import { describe, expect, it } from "vitest";
import { POLL_INTERVAL_MS } from "../lib/polling";
import { runRefetchInterval } from "./(app)/runs/[rid]/progress/format";

describe("run progress polling rule", () => {
  it("polls every 2 s while the run can still move on its own", () => {
    expect(POLL_INTERVAL_MS).toBe(2000);
    expect(runRefetchInterval("queued")).toBe(2000);
    expect(runRefetchInterval("running")).toBe(2000);
    expect(runRefetchInterval(undefined)).toBe(2000);
  });

  it("stops at every waiting and final state", () => {
    for (const s of ["waiting_review", "waiting_supplement", "waiting_publish", "published", "rejected", "failed", "invalidated"] as const) {
      expect(runRefetchInterval(s)).toBe(false);
    }
  });
});
