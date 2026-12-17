import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL, PROJECTS } from "./data";
import { seededRuns } from "./findings";

type RunRequest = components["schemas"]["RunRequest"];
type RunPreviewResponse = components["schemas"]["RunPreviewResponse"];
type RunDetail = components["schemas"]["RunDetail"];
type RunStep = components["schemas"]["RunStep"];
type RunStatus = components["schemas"]["RunStatus"];
type StepStatus = components["schemas"]["StepStatus"];
type RunInput = components["schemas"]["RunInput"];

const sha = (c: string) => c.repeat(64);

const INPUT_CONTRACT: RunInput = { role: "contract", title: "VL_조건서.pdf", version_label: "v1", is_mock: true, sha256: sha("a") };
const INPUT_MODEL: RunInput = { role: "model", title: "VL_모델.xlsx", version_label: "v1", is_mock: true, sha256: sha("b") };
const INPUT_ACTUALS: RunInput = { role: "actuals", title: "VL_운영기록.csv", version_label: "v1", is_mock: true, sha256: sha("c") };

// Invented scenarios per project so every preview state is reachable in the mock deployment:
// VL is the normal case with one excluded version, AT has a gap and a version conflict, EMPTY has nothing.
export function previewFor(req: RunRequest): RunPreviewResponse {
  if (req.project_id === PID_VL) {
    return {
      inputs: [INPUT_CONTRACT, INPUT_MODEL, INPUT_ACTUALS],
      exclusions: [{ title: "VL_조건서.pdf", version_label: "v0", reason: "superseded" }],
      missing: [],
      version_conflicts: [],
      warnings: [],
    };
  }
  if (req.project_id === PID_AT) {
    return {
      inputs: [INPUT_CONTRACT, INPUT_MODEL],
      exclusions: [{ title: "VL_운영기록.csv", version_label: "v2", reason: "not_valid_on_reference_date" }],
      missing: ["actuals"],
      version_conflicts: [{ role: "contract", candidate_version_ids: ["40000000-0000-4000-8000-0000000000c1", "40000000-0000-4000-8000-0000000000c2"] }],
      warnings: [{ code: "FEW_INPUTS", message: "운영 실적이 없어 관련 항목은 판단 불가로 이어집니다." }],
    };
  }
  return { inputs: [], exclusions: [], missing: ["contract", "model", "actuals"], version_conflicts: [], warnings: [] };
}

type Stored = { run: RunDetail; reads: number };
const runs = new Map<string, Stored>();

// Status a decision moved a run to; it wins over the seeded or simulated status afterwards.
const statusOverride = new Map<string, RunStatus>();

export function resetRuns(): void {
  runs.clear();
  statusOverride.clear();
}

export function setRunStatus(rid: string, status: RunStatus): void {
  statusOverride.set(rid, status);
}

// Created runs only reach waiting_review after enough reads; seeded runs are always there.
export function isWaitingReview(rid: string): boolean {
  const o = statusOverride.get(rid);
  if (o !== undefined) return o === "waiting_review";
  if (seeded(rid)) return true;
  const s = runs.get(rid);
  return s !== undefined && s.reads > PHASES.length;
}

function withOverride(run: RunDetail): RunDetail {
  const o = statusOverride.get(run.id);
  if (o === undefined) return run;
  // A retried run's failed step is finished by the time it stops again.
  const steps = run.steps.map((st) => (st.status === "failed" ? { ...st, status: "done" as const, ended_at: "2030-07-02T00:00:00Z" } : st));
  return { ...run, steps, status: o, current_node: o === "waiting_review" ? run.current_node : null };
}

const NODES: readonly { node: string; label: string; stage: 1 | 2 | 3 }[] = [
  { node: "intake", label: "접수", stage: 1 },
  { node: "index_clauses", label: "조항 색인", stage: 1 },
  { node: "map_model", label: "모델 셀 매핑", stage: 1 },
  { node: "prep_actuals", label: "실적 정규화·시장가격", stage: 1 },
  { node: "resolve_rules", label: "규칙 확정", stage: 1 },
  { node: "compare", label: "대조·판정", stage: 2 },
  { node: "explain", label: "원인 분석", stage: 3 },
  { node: "review_gate", label: "검토 필요 판단", stage: 3 },
  { node: "human_review", label: "사람 검토", stage: 3 },
  { node: "draft", label: "초안 작성", stage: 3 },
  { node: "publish_gate", label: "발행 확인", stage: 3 },
  { node: "publish", label: "내부 발행", stage: 3 },
];

// Each poll moves the run one phase; it ends stopped at waiting_review (the demo's human step).
const PHASES: readonly { running: readonly string[]; done: readonly string[] }[] = [
  { running: ["index_clauses", "map_model", "prep_actuals"], done: ["intake"] },
  { running: ["resolve_rules"], done: ["intake", "index_clauses", "map_model", "prep_actuals"] },
  { running: ["compare"], done: ["intake", "index_clauses", "map_model", "prep_actuals", "resolve_rules"] },
  { running: ["explain"], done: ["intake", "index_clauses", "map_model", "prep_actuals", "resolve_rules", "compare"] },
];

function stepsAt(reads: number): { steps: RunStep[]; status: RunStatus; current: string | null } {
  const finished = reads > PHASES.length;
  const phase = PHASES[Math.min(reads, PHASES.length) - 1];
  const steps = NODES.map((n): RunStep => {
    let status: StepStatus = "pending";
    if (finished) {
      status = n.stage === 3 && n.node !== "explain" ? (n.node === "review_gate" ? "waiting" : "pending") : "done";
    } else if (phase?.done.includes(n.node)) status = "done";
    else if (phase?.running.includes(n.node)) status = "running";
    const summary: Record<string, number> = n.node === "index_clauses" && status === "done" ? { work: 3, reuse: 8, clauses: 214 } : n.node === "map_model" && status === "done" ? { work: 1, reuse: 4 } : {};
    const ended_at = status === "done" ? `2030-07-01T00:${String(NODES.indexOf(n) + 10).padStart(2, "0")}:00Z` : null;
    return { node: n.node, label: n.label, stage: n.stage, status, summary, ended_at };
  });
  if (finished) return { steps, status: "waiting_review", current: "review_gate" };
  return { steps, status: "running", current: phase?.running[0] ?? null };
}

export function createRun(req: RunRequest): { run: RunDetail; existing: boolean } {
  for (const s of runs.values()) {
    const r = s.run;
    if (r.project.id === req.project_id && r.period.start === req.period.start && r.period.end === req.period.end) {
      return { run: r, existing: true };
    }
  }
  const project = PROJECTS.find((p) => p.id === req.project_id);
  const preview = previewFor(req);
  const id = `90000000-0000-4000-8000-${String(runs.size + 1).padStart(12, "0")}`;
  const now = "2030-10-01T09:00:00Z";
  const run: RunDetail = {
    id,
    run_no: `RUN-${String(runs.size + 1).padStart(3, "0")}`,
    project: { id: req.project_id, code: project?.code ?? "VL-001", name: project?.name ?? "사업" },
    period: req.period,
    reference_date: req.reference_date,
    status: "queued",
    current_node: null,
    counts: { caution: 0, human_check: 0, normal: 0, pending_approval: 0, suspected_breach: 0, undeterminable: 0, excluded: 0, unevaluated: 0 },
    created_at: now,
    updated_at: now,
    parent_run_id: null,
    input_set_id: null,
    steps: NODES.map((n) => ({ node: n.node, label: n.label, stage: n.stage, status: "pending", summary: {} })),
    inputs: preview.inputs,
    exclusions: preview.exclusions,
    missing: preview.missing,
    warnings: preview.warnings,
  };
  runs.set(id, { run, reads: 0 });
  return { run, existing: false };
}

// Two finished rounds of one project (R2 follows R1) so the findings screens have a before and after without polling.
function seeded(rid: string): RunDetail | undefined {
  return seededRuns({ steps: stepsAt(PHASES.length + 1).steps, inputs: [INPUT_CONTRACT, INPUT_MODEL, INPUT_ACTUALS] }).get(rid);
}

// Reads a run without advancing its mock progress; the findings handlers only need its identity.
export function peekRun(rid: string): RunDetail | undefined {
  const run = seeded(rid) ?? runs.get(rid)?.run;
  return run && withOverride(run);
}

export function readRun(rid: string): RunDetail | undefined {
  const fixed = seeded(rid);
  if (fixed) return withOverride(fixed);
  const s = runs.get(rid);
  if (!s) return undefined;
  s.reads += 1;
  const { steps, status, current } = stepsAt(s.reads);
  return withOverride({ ...s.run, steps, status, current_node: current });
}

