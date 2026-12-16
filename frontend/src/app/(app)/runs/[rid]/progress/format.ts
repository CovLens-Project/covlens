import type { components } from "@covlens/contracts";
import { POLL_INTERVAL_MS } from "../../../../../lib/polling";

type RunStatus = components["schemas"]["RunStatus"];

// Only these states can still change by themselves; waiting_* needs a person and the rest are final (05 §2.4).
const ACTIVE: readonly RunStatus[] = ["queued", "running"];

export function runRefetchInterval(status: RunStatus | undefined): number | false {
  return status === undefined || ACTIVE.includes(status) ? POLL_INTERVAL_MS : false;
}

// 03 §2: the three prep branches run at the same time and join at resolve_rules.
export const PARALLEL_NODES: readonly string[] = ["index_clauses", "map_model", "prep_actuals"];
