import type { components } from "@covlens/contracts";
import { POLL_INTERVAL_MS } from "../../../../../lib/polling";

type RunStatus = components["schemas"]["RunStatus"];
type RunStep = components["schemas"]["RunStep"];

// Only these states can still change by themselves; waiting_* needs a person and the rest are final (05 §2.4).
const ACTIVE: readonly RunStatus[] = ["queued", "running"];

export function runRefetchInterval(status: RunStatus | undefined): number | false {
  return status === undefined || ACTIVE.includes(status) ? POLL_INTERVAL_MS : false;
}

// The graph's nodes (03 §2) folded into the six stages the wireframe shows; the three prep branches are one stage.
export const STAGES = [
  { key: "st_intake", nodes: ["intake"] },
  { key: "st_prep", nodes: ["index_clauses", "map_model", "prep_actuals"] },
  { key: "st_rules", nodes: ["resolve_rules"] },
  { key: "st_compare", nodes: ["compare"] },
  { key: "st_explain", nodes: ["explain"] },
  { key: "st_publish", nodes: ["review_gate", "human_review", "draft", "publish_gate", "publish"] },
] as const satisfies readonly { key: string; nodes: readonly string[] }[];

// "hold": a node of the stage is waiting for a person (step status waiting).
export type StageState = "done" | "on" | "fail" | "skip" | "wait" | "hold";

export function stageState(steps: readonly RunStep[], nodes: readonly string[]): StageState {
  const own = steps.filter((s) => nodes.includes(s.node));
  if (own.length === 0) return "wait";
  if (own.some((s) => s.status === "failed")) return "fail";
  if (own.some((s) => s.status === "waiting")) return "hold";
  if (own.every((s) => s.status === "skipped")) return "skip";
  if (own.every((s) => s.status === "done" || s.status === "skipped")) return "done";
  if (own.some((s) => s.status !== "pending")) return "on";
  return "wait";
}

// A stage ends when its last node ends.
export function stageEndedAt(steps: readonly RunStep[], nodes: readonly string[]): string | null {
  const ends = steps.filter((s) => nodes.includes(s.node) && s.ended_at).map((s) => s.ended_at as string);
  return ends.length === 0 ? null : ends.sort().at(-1) ?? null;
}

// The publish stage reads "사람 검토" while the person-review nodes are the ones waiting.
const REVIEW_NODES: readonly string[] = ["review_gate", "human_review"];
export function stageTitleKey(stage: { key: string }, steps: readonly RunStep[]): string {
  const waitingReview = steps.some((s) => s.status === "waiting" && REVIEW_NODES.includes(s.node));
  return stage.key === "st_publish" && waitingReview ? "st_review" : stage.key;
}

// A stage starts when its first node starts; the screen counts up from there while it runs.
export function stageStartedAt(steps: readonly RunStep[], nodes: readonly string[]): string | null {
  const starts = steps.filter((s) => nodes.includes(s.node) && s.started_at).map((s) => s.started_at as string);
  return starts.length === 0 ? null : starts.sort()[0] ?? null;
}

// Whole seconds since `from`; a clock slightly behind the server must not show a negative time.
export function elapsedSeconds(from: string, nowMs: number): number {
  return Math.max(0, Math.floor((nowMs - Date.parse(from)) / 1000));
}

// Where a failed run stopped: the step marked failed, else the one still running when it died, else the last one it reached.
// The server stores no failure message, so the step's name is the only reason a person can be told.
export function stoppedStep(steps: readonly RunStep[]): RunStep | undefined {
  return steps.find((s) => s.status === "failed") ?? steps.find((s) => s.status === "running") ?? [...steps].reverse().find((s) => s.status !== "pending");
}
